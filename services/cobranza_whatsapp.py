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
    """
    actualizar_mora_fn: función actualizar_mora_credito de app.py para liquidar la mora al día.
    modo_prueba=True: No envía a Meta, solo simula y guarda como 'SIMULADO'.
    telefono_override='57310...': Si se indica, envía todos los mensajes de prueba a ese número.
    """
    hoy = hoy_colombia()
    fecha_objetivo_5d = hoy + timedelta(days=5)
    hace_7_dias = hoy - timedelta(days=7)
    resumen = {"preventivos": 0, "mora": 0, "omitidos": 0, "errores": 0, "detalles": []}

    # 1. Actualizar la mora al día de hoy en todos los créditos activos antes de consultar
    creditos_activos = Credito.query.filter(Credito.fecha_liquidacion.is_(None)).all()
    if actualizar_mora_fn:
        for cr in creditos_activos:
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
        tiene_mora = (
            db.session.query(Cuota.id)
            .filter(
                Cuota.credito_id == credito.id,
                Cuota.estado.in_(["PENDIENTE", "EN MORA", "ABONO"]),
                Cuota.saldo_pendiente > 0,
                func.date(Cuota.fecha_pago) <= hoy
            )
            .first()
        )
        if tiene_mora:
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
        params = [
            credito.cliente,                          # {{1}} Nombre cliente
            formatear_cop(cuota.saldo_pendiente),     # {{2}} Valor cuota
            fecha_str                                 # {{3}} Fecha de pago cuota
        ]
        ok, resp = enviar_plantilla_meta(
            telefono, "mrecordatorio_5dias_preventivo_cuota", params, modo_prueba=modo_prueba
        )

        estado = "SIMULADO" if modo_prueba else ("ENVIADO" if ok else "ERROR")
        if ok:
            resumen["preventivos"] += 1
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
        resumen["detalles"].append(f"PREVENTIVO | {credito.cliente} ({telefono}) -> {estado}")

    # ---------------------------------------------------------
    # 3. CARTERA CRÍTICA (CLIENTES EN MORA - 1 VEZ POR SEMANA)
    # ---------------------------------------------------------
    for credito in creditos_activos:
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

        params = [
            credito.cliente,                          # {{1}} Nombre cliente
            pagare_str,                               # {{3}} Número de pagaré
            formatear_cop(cuota_pendiente_total),     # {{4}} Cartera vencida
            formatear_cop(mora_total),                # {{5}} Mora causada
            formatear_cop(deuda_total_fecha),          # {{6}} Total deuda
            str(cuotas_vencidas)                      # {{2}} Número de cuotas vencidas
        ]
        ok, resp = enviar_plantilla_meta(
            telefono, "mnotificacion_cartera_critica_juridico", params, modo_prueba=modo_prueba
        )

        estado = "SIMULADO" if modo_prueba else ("ENVIADO" if ok else "ERROR")
        if ok:
            resumen["mora"] += 1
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
        resumen["detalles"].append(f"MORA | {credito.cliente} ({telefono}) -> {estado}")

    db.session.commit()
    return resumen