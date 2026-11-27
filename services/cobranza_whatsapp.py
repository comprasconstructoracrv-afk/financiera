import os
import re
import requests
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import func
from models import db, Credito, Cuota, NotificacionWhatsApp

ZONA_COLOMBIA = ZoneInfo("America/Bogota")


def hoy_colombia():
    return datetime.now(ZONA_COLOMBIA).date()


def formatear_cop(valor):
    # Sin el signo $ porque la plantilla de Meta ya lo tiene incluido (${{4}})
    return f"{int(round(float(valor or 0))):,}".replace(",", ".")


def limpiar_telefono(prefijo, telefono):
    if not telefono:
        return None
    solo_digitos = re.sub(r"\D", "", str(telefono))
    if not solo_digitos or len(solo_digitos) < 7:
        return None
    pref = re.sub(r"\D", "", str(prefijo or "57")) or "57"
    if solo_digitos.startswith(pref) and len(solo_digitos) >= 11:
        return solo_digitos
    return f"{pref}{solo_digitos}"


def registrar_en_chatwoot(telefono_digitos, nombre_cliente, texto_mensaje):
    """
    Busca o crea el contacto en Chatwoot y registra el mensaje enviado
    en su conversación para que las asesoras vean el historial completo.
    Si faltan variables de Chatwoot, omite silenciosamente sin afectar el cobro.
    """
    base_url = (os.environ.get("CHATWOOT_URL") or "").rstrip("/")
    account_id = os.environ.get("CHATWOOT_ACCOUNT_ID")
    inbox_id = os.environ.get("CHATWOOT_INBOX_ID")
    api_token = os.environ.get("CHATWOOT_API_TOKEN")

    if not all([base_url, account_id, inbox_id, api_token]):
        return

    headers = {
        "api_access_token": api_token,
        "Content-Type": "application/json"
    }
    telefono_e164 = f"+{telefono_digitos}"

    try:
        # 1. Buscar contacto por teléfono
        url_search = f"{base_url}/api/v1/accounts/{account_id}/contacts/search"
        resp_search = requests.get(url_search, headers=headers, params={"q": telefono_digitos}, timeout=10)
        contact_id = None
        if resp_search.status_code == 200:
            payload_list = resp_search.json().get("payload", [])
            if payload_list:
                contact_id = payload_list[0].get("id")

        # 2. Si no existe, crear el contacto
        if not contact_id:
            url_contacts = f"{base_url}/api/v1/accounts/{account_id}/contacts"
            resp_create = requests.post(
                url_contacts,
                headers=headers,
                json={
                    "inbox_id": int(inbox_id),
                    "name": nombre_cliente or telefono_e164,
                    "phone_number": telefono_e164
                },
                timeout=10
            )
            if resp_create.status_code in (200, 201):
                contact_id = resp_create.json().get("payload", {}).get("contact", {}).get("id")

        if not contact_id:
            return

        # 3. Buscar conversación abierta/existente del contacto en esa bandeja
        url_conv_list = f"{base_url}/api/v1/accounts/{account_id}/contacts/{contact_id}/conversations"
        resp_convs = requests.get(url_conv_list, headers=headers, timeout=10)
        conversation_id = None
        if resp_convs.status_code == 200:
            for conv in resp_convs.json().get("payload", []):
                if str(conv.get("inbox_id")) == str(inbox_id):
                    conversation_id = conv.get("id")
                    break

        # 4. Si no tiene conversación previa, crear una nueva
        if not conversation_id:
            url_new_conv = f"{base_url}/api/v1/accounts/{account_id}/conversations"
            resp_new_conv = requests.post(
                url_new_conv,
                headers=headers,
                json={
                    "source_id": telefono_digitos,
                    "inbox_id": int(inbox_id),
                    "contact_id": contact_id
                },
                timeout=10
            )
            if resp_new_conv.status_code in (200, 201):
                conversation_id = resp_new_conv.json().get("id")

        if not conversation_id:
            return

        # 5. Registrar el texto como nota privada informativa para las asesoras
        # (evita que Chatwoot intente reenviarlo duplicado a Meta)
        url_msg = f"{base_url}/api/v1/accounts/{account_id}/conversations/{conversation_id}/messages"
        requests.post(
            url_msg,
            headers=headers,
            json={
                "content": f"🤖 [Cobranza Automática WhatsApp]\n{texto_mensaje}",
                "message_type": "outgoing",
                "private": True
            },
            timeout=10
        )
    except Exception as e:
        print(f"[CHATWOOT SYNC] No se pudo registrar mensaje para {telefono_digitos}: {e}", flush=True)


def enviar_plantilla_meta(telefono, nombre_plantilla, parametros_texto, modo_prueba=False):
    if modo_prueba:
        return True, f"[MODO PRUEBA] Plantilla: {nombre_plantilla} | Params: {parametros_texto}"

    phone_id = os.environ.get("WHATSAPP_PHONE_ID")
    token = os.environ.get("WHATSAPP_TOKEN")
    if not phone_id or not token:
        return False, "Faltan variables WHATSAPP_PHONE_ID o WHATSAPP_TOKEN"

    url = f"https://graph.facebook.com/v21.0/{phone_id}/messages"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }
    payload = {
        "messaging_product": "whatsapp",
        "to": telefono,
        "type": "template",
        "template": {
            "name": nombre_plantilla,
            "language": {"code": "es_CO"},
            "components": [
                {
                    "type": "body",
                    "parameters": [{"type": "text", "text": str(p)} for p in parametros_texto]
                }
            ]
        }
    }

    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=15)
        data = resp.json()
        if resp.status_code in (200, 201):
            msg_id = data.get("messages", [{}])[0].get("id", "OK")
            return True, msg_id
        return False, str(data)
    except Exception as e:
        return False, str(e)


def ejecutar_cobranza_diaria(actualizar_mora_fn=None, modo_prueba=False, telefono_override=None):
    hoy = hoy_colombia()
    fecha_objetivo_5d = hoy + timedelta(days=5)
    hace_7_dias = hoy - timedelta(days=7)
    resumen = {"preventivos": 0, "mora": 0, "omitidos": 0, "errores": 0, "detalles": []}

    # 1. Filtrar solo créditos activos que tengan cuotas vencidas hoy para recalcular mora rápido
    ids_creditos_en_mora = (
        db.session.query(Cuota.credito_id)
        .join(Credito, Cuota.credito_id == Credito.id)
        .filter(
            Credito.fecha_liquidacion.is_(None),
            Cuota.estado.in_(["PENDIENTE", "EN MORA", "ABONO"]),
            Cuota.saldo_pendiente > 0,
            func.date(Cuota.fecha_pago) <= hoy
        )
        .distinct()
        .all()
    )
    ids_mora = [row[0] for row in ids_creditos_en_mora]
    creditos_en_mora = Credito.query.filter(Credito.id.in_(ids_mora)).all() if ids_mora else []

    if actualizar_mora_fn and creditos_en_mora:
        for cr in creditos_en_mora:
            actualizar_mora_fn(cr)
        db.session.commit()

    # ---------------------------------------------------------
    # 2. RECORDATORIOS PREVENTIVOS (5 DÍAS ANTES DEL VENCIMIENTO)
    # ---------------------------------------------------------
    cuotas_preventivas = (
        db.session.query(Cuota, Credito)
        .join(Credito, Cuota.credito_id == Credito.id)
        .filter(
            Credito.fecha_liquidacion.is_(None),
            Cuota.estado.in_(["PENDIENTE", "ABONO"]),
            Cuota.saldo_pendiente > 0,
            func.date(Cuota.fecha_pago) == fecha_objetivo_5d
        )
        .all()
    )

    for cuota, credito in cuotas_preventivas:
        if credito.id in ids_mora:
            continue

        ya_enviado = NotificacionWhatsApp.query.filter(
            NotificacionWhatsApp.credito_id == credito.id,
            NotificacionWhatsApp.cuota_numero == cuota.numero,
            NotificacionWhatsApp.tipo_alerta == "PREVENTIVO_5D",
            NotificacionWhatsApp.estado_envio.in_(["ENVIADO", "SIMULADO"])
        ).first()
        if ya_enviado:
            resumen["omitidos"] += 1
            continue

        telefono = telefono_override or limpiar_telefono(credito.prefijo_1, credito.telefono_1)
        if not telefono:
            resumen["omitidos"] += 1
            continue

        fecha_str = cuota.fecha_pago.strftime("%d/%m/%Y")
        valor_cuota_fmt = formatear_cop(cuota.saldo_pendiente)
        params = [
            credito.cliente,      # {{1}} Nombre cliente
            valor_cuota_fmt,      # {{2}} Valor cuota
            fecha_str             # {{3}} Fecha de pago cuota
        ]
        ok, resp = enviar_plantilla_meta(
            telefono, "mrecordatorio_5dias_preventivo_cuota", params, modo_prueba=modo_prueba
        )

        estado = "SIMULADO" if modo_prueba else ("ENVIADO" if ok else "ERROR")
        if ok:
            resumen["preventivos"] += 1
            if not modo_prueba:
                texto_cw = (
                    f"Recordatorio preventivo (5 días): Cuota #{cuota.numero} "
                    f"por ${valor_cuota_fmt} con vencimiento el {fecha_str}."
                )
                registrar_en_chatwoot(telefono, credito.cliente, texto_cw)
        else:
            resumen["errores"] += 1

        registro = NotificacionWhatsApp(
            credito_id=credito.id,
            pagare_numero=str(credito.numero_pagare or credito.id),
            cuota_numero=cuota.numero,
            tipo_alerta="PREVENTIVO_5D",
            telefono_destino=telefono,
            fecha_envio=hoy,
            estado_envio=estado,
            respuesta_meta=resp
        )
        db.session.add(registro)
        db.session.commit()
        resumen["detalles"].append(f"PREVENTIVO | {credito.cliente} ({telefono}) -> {estado}")

    # ---------------------------------------------------------
    # 3. CARTERA CRÍTICA (CLIENTES EN MORA - 1 VEZ POR SEMANA)
    # ---------------------------------------------------------
    for credito in creditos_en_mora:
        cuotas_exigibles_hoy = []
        for c in credito.cuotas_rel:
            fecha_c = c.fecha_pago.date() if isinstance(c.fecha_pago, datetime) else c.fecha_pago
            if c.estado in ["PENDIENTE", "EN MORA", "ABONO"] and (c.saldo_pendiente or 0) > 0 and fecha_c <= hoy:
                cuotas_exigibles_hoy.append(c)

        if not cuotas_exigibles_hoy:
            continue

        ya_enviado_semana = NotificacionWhatsApp.query.filter(
            NotificacionWhatsApp.credito_id == credito.id,
            NotificacionWhatsApp.cuota_numero == 0,
            NotificacionWhatsApp.tipo_alerta == "MORA_CRITICA",
            NotificacionWhatsApp.estado_envio.in_(["ENVIADO", "SIMULADO"]),
            NotificacionWhatsApp.fecha_envio > hace_7_dias
        ).first()
        if ya_enviado_semana:
            resumen["omitidos"] += 1
            continue

        telefono = telefono_override or limpiar_telefono(credito.prefijo_1, credito.telefono_1)
        if not telefono:
            resumen["omitidos"] += 1
            continue

        cuotas_vencidas = len(cuotas_exigibles_hoy)
        cuota_pendiente_total = round(sum((c.saldo_pendiente or 0) for c in cuotas_exigibles_hoy), 2)
        mora_total = round(sum((c.interes_mora or 0) for c in cuotas_exigibles_hoy), 2)
        deuda_total_fecha = round(cuota_pendiente_total + mora_total, 2)
        pagare_str = str(credito.numero_pagare or credito.id)

        cartera_fmt = formatear_cop(cuota_pendiente_total)
        mora_fmt = formatear_cop(mora_total)
        total_fmt = formatear_cop(deuda_total_fecha)

        params = [
            credito.cliente,          # {{1}} Nombre cliente
            pagare_str,               # {{3}} Número de pagaré
            cartera_fmt,              # {{4}} Cartera vencida
            mora_fmt,                 # {{5}} Mora causada
            total_fmt,                # {{6}} Total deuda
            str(cuotas_vencidas)      # {{2}} Número de cuotas vencidas
        ]
        ok, resp = enviar_plantilla_meta(
            telefono, "mnotificacion_cartera_critica_juridico", params, modo_prueba=modo_prueba
        )

        estado = "SIMULADO" if modo_prueba else ("ENVIADO" if ok else "ERROR")
        if ok:
            resumen["mora"] += 1
            if not modo_prueba:
                texto_cw = (
                    f"Notificación de mora (Pagaré {pagare_str}): {cuotas_vencidas} cuota(s) vencida(s). "
                    f"Capital/Cuota: ${cartera_fmt} | Mora: ${mora_fmt} | Total a la fecha: ${total_fmt}."
                )
                registrar_en_chatwoot(telefono, credito.cliente, texto_cw)
        else:
            resumen["errores"] += 1

        registro = NotificacionWhatsApp(
            credito_id=credito.id,
            pagare_numero=pagare_str,
            cuota_numero=0,
            tipo_alerta="MORA_CRITICA",
            telefono_destino=telefono,
            fecha_envio=hoy,
            estado_envio=estado,
            respuesta_meta=resp
        )
        db.session.add(registro)
        db.session.commit()
        resumen["detalles"].append(f"MORA | {credito.cliente} ({telefono}) -> {estado}")

    return resumen