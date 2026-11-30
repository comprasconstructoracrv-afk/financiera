import smtplib

from flask import Flask, current_app, make_response, render_template, request, redirect, session, flash, url_for, send_file
from models import db, Usuario, Credito, Cuota, Pago, ConfiguracionTasa, TasaPeriodo, Sede, TasaInteresVariable, InyeccionCapital, CambioTasaInteresCredito, AbonoCapital, LlamadaCliente, NotificacionWhatsApp
from datetime import datetime, date, timedelta
import calendar
import os
from io import BytesIO
from math import floor
import pandas as pd

from flask_mail import Mail, Message
from dotenv import load_dotenv

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, KeepTogether
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.lib.utils import ImageReader
from sqlalchemy.orm import aliased

app = Flask(__name__)
app.secret_key = "supersecretkey"

database_url = os.getenv('DATABASE_URL', 'sqlite:///financiera.db')
if database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql://", 1)

app.config['SQLALCHEMY_DATABASE_URI'] = database_url
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    # Detectar el binario de Chromium instalado por Nixpacks

app.config['MAIL_DEFAULT_SENDER'] = os.environ.get('MAIL_DEFAULT_SENDER')
app.config['BREVO_API_KEY'] = os.environ.get('BREVO_API_KEY')
app.config['BREVO_API_KEY_SMS'] = os.environ.get('BREVO_API_KEY_SMS')


mail = Mail(app)

db.init_app(app)

from sqlalchemy import cast, func, inspect

with app.app_context():
    inspector = inspect(db.engine)
    columnas_credito = [col['name'] for col in inspector.get_columns('credito')]

    if 'tipo_documento' not in columnas_credito:
        db.session.execute(
            db.text("ALTER TABLE credito ADD COLUMN tipo_documento VARCHAR(20) DEFAULT 'CC'")
        )
        db.session.commit()

    inspector = inspect(db.engine)

    columnas_abono = [col['name'] for col in inspector.get_columns('abono_capital')]

    if 'activo' not in columnas_abono:
        db.session.execute(
            db.text("ALTER TABLE abono_capital ADD COLUMN activo BOOLEAN DEFAULT TRUE")
        )

    if 'reversado' not in columnas_abono:
        db.session.execute(
            db.text("ALTER TABLE abono_capital ADD COLUMN reversado BOOLEAN DEFAULT FALSE")
        )

    if 'motivo_reversion' not in columnas_abono:
        db.session.execute(
            db.text("ALTER TABLE abono_capital ADD COLUMN motivo_reversion TEXT")
        )

    if 'fecha_reversion' not in columnas_abono:
        db.session.execute(
            db.text("ALTER TABLE abono_capital ADD COLUMN fecha_reversion TIMESTAMP")
        )

    db.session.execute(
        db.text("UPDATE abono_capital SET activo = TRUE WHERE activo IS NULL")
    )

    db.session.execute(
        db.text("UPDATE abono_capital SET reversado = FALSE WHERE reversado IS NULL")
    )

    db.session.commit()

@app.template_filter('cop')
def formato_cop(valor):
    try:
        if valor is None:
            return "$ 0"
        valor = int(round(float(valor)))
        return "$ {:,}".format(valor).replace(",", ".")
    except:
        return "$ 0"

MESES_ES = {
    1: "ENERO", 2: "FEBRERO", 3: "MARZO", 4: "ABRIL",
    5: "MAYO", 6: "JUNIO", 7: "JULIO", 8: "AGOSTO",
    9: "SEPTIEMBRE", 10: "OCTUBRE", 11: "NOVIEMBRE", 12: "DICIEMBRE"
}

def fecha_recibo_es(fecha):
    return f"{fecha.day:02d} {MESES_ES[fecha.month]} {fecha.year}"

UNIDADES = (
    '', 'UNO', 'DOS', 'TRES', 'CUATRO', 'CINCO', 'SEIS', 'SIETE', 'OCHO', 'NUEVE'
)
DECENAS = (
    'DIEZ', 'ONCE', 'DOCE', 'TRECE', 'CATORCE', 'QUINCE',
    'DIECISEIS', 'DIECISIETE', 'DIECIOCHO', 'DIECINUEVE'
)
DIEZ_DIEZ = (
    '', '', 'VEINTE', 'TREINTA', 'CUARENTA', 'CINCUENTA',
    'SESENTA', 'SETENTA', 'OCHENTA', 'NOVENTA'
)
CIENTOS = (
    '', 'CIENTO', 'DOSCIENTOS', 'TRESCIENTOS', 'CUATROCIENTOS',
    'QUINIENTOS', 'SEISCIENTOS', 'SETECIENTOS', 'OCHOCIENTOS', 'NOVECIENTOS'
)

MESES_ES_TEXTO = {
    1: "Enero", 2: "Febrero", 3: "Marzo", 4: "Abril",
    5: "Mayo", 6: "Junio", 7: "Julio", 8: "Agosto",
    9: "Septiembre", 10: "Octubre", 11: "Noviembre", 12: "Diciembre"
}

DIAS_ES = {
    0: "Lunes", 1: "Martes", 2: "Miércoles", 3: "Jueves",
    4: "Viernes", 5: "Sábado", 6: "Domingo"
}

def fecha_larga_es(fecha):
    return f"{DIAS_ES[fecha.weekday()]}, {fecha.day:02d} de {MESES_ES_TEXTO[fecha.month]} del {fecha.year}"

def fecha_documento_es(fecha):
    return f"{fecha.day:02d} de {MESES_ES_TEXTO[fecha.month]} del {fecha.year}"

def convertir_menor_100(n):
    if n < 10:
        return UNIDADES[n]
    if 10 <= n < 20:
        return DECENAS[n - 10]
    if 20 <= n < 30:
        if n == 20:
            return 'VEINTE'
        return 'VEINTI' + UNIDADES[n - 20].lower()
    d = n // 10
    u = n % 10
    if u == 0:
        return DIEZ_DIEZ[d]
    return f"{DIEZ_DIEZ[d]} Y {UNIDADES[u]}"

def convertir_menor_1000(n):
    if n == 0:
        return ''
    if n == 100:
        return 'CIEN'
    c = n // 100
    resto = n % 100
    if c == 0:
        return convertir_menor_100(resto)
    if resto == 0:
        return CIENTOS[c]
    return f"{CIENTOS[c]} {convertir_menor_100(resto)}"

def numero_a_letras(n):
    n = int(round(n))
    if n == 0:
        return 'CERO PESOS'

    millones = n // 1000000
    miles = (n % 1000000) // 1000
    cientos = n % 1000

    partes = []

    if millones:
        if millones == 1:
            partes.append('UN MILLON')
        else:
            partes.append(f"{convertir_menor_1000(millones)} MILLONES")

    if miles:
        if miles == 1:
            partes.append('MIL')
        else:
            partes.append(f"{convertir_menor_1000(miles)} MIL")

    if cientos:
        partes.append(convertir_menor_1000(cientos))

    texto = ' '.join(partes).replace('  ', ' ').strip().upper()
    return f"{texto} PESOS"

def truncar_texto(canvas_obj, texto, x, y, ancho_max, font_name="Helvetica", font_size=10):
    texto = str(texto or "")
    while stringWidth(texto, font_name, font_size) > ancho_max and len(texto) > 0:
        texto = texto[:-1]
    canvas_obj.setFont(font_name, font_size)
    canvas_obj.drawString(x, y, texto)

def limpiar_valor_moneda(valor):
    if valor is None:
        return 0.0

    texto = str(valor).strip()
    texto = texto.replace('$', '').replace('.', '').replace(',', '').replace(' ', '')

    if texto == '':
        return 0.0

    return float(texto)


# 🔢 FUNCIÓN DE CÁLCULO
def calcular_cuota(monto, interes, cuotas):
    i = interes / 100
    cuota = monto * (i * (1 + i) ** cuotas) / ((1 + i) ** cuotas - 1)
    return round(cuota, 2)

def sumar_meses(fecha_base, meses, dia_fijo=None):
    """
    Mantiene el día original del crédito.
    Si el mes no tiene ese día (ej: febrero),
    usa el último día del mes.
    """

    if dia_fijo is None:
        dia_fijo = fecha_base.day

    mes = fecha_base.month - 1 + meses
    anio = fecha_base.year + mes // 12
    mes = mes % 12 + 1

    ultimo_dia_mes = calendar.monthrange(anio, mes)[1]
    dia = min(dia_fijo, ultimo_dia_mes)

    return datetime(anio, mes, dia)

def convertir_tasa_anual_a_mensual(tasa_anual):
    return round((((1 + (tasa_anual / 100)) ** (1/12)) - 1) * 100, 6)

def convertir_tasa_mensual_a_diaria(tasa_mensual):
    return round((tasa_mensual / 100) / 30, 10)

def obtener_o_crear_tasa_periodo(anio, mes, tasa_anual_base):
    tasa = TasaPeriodo.query.filter_by(anio=anio, mes=mes).first()

    if not tasa:
        tasa_mensual = convertir_tasa_anual_a_mensual(tasa_anual_base)
        tasa_diaria = convertir_tasa_mensual_a_diaria(tasa_mensual)

        tasa = TasaPeriodo(
            anio=anio,
            mes=mes,
            tasa_anual=tasa_anual_base,
            tasa_mensual=tasa_mensual,
            tasa_diaria=tasa_diaria
        )
        db.session.add(tasa)
        db.session.flush()

    return tasa


def generar_cuotas(credito_id, monto, interes, cuotas, fecha_base):
    saldo = round(monto, 2)
    tasa = interes / 100
    cuota_fija = calcular_cuota(monto, interes, cuotas)

    dia_original = fecha_base.day

    for n in range(cuotas):
        saldo_inicial = round(saldo, 2)
        interes_mes = round(saldo_inicial * tasa, 2)
        capital = round(cuota_fija - interes_mes, 2)
        saldo = round(saldo_inicial - capital, 2)

        if saldo < 0:
            capital = round(capital + saldo, 2)
            saldo = 0

        fecha_pago = sumar_meses(fecha_base, n, dia_fijo=dia_original)

        cuota = Cuota(
            credito_id=credito_id,
            numero=n + 1,
            fecha_pago=fecha_pago,
            saldo_inicial=saldo_inicial,
            valor_cuota=round(cuota_fija, 2),
            capital=capital,
            interes=interes_mes,
            saldo_restante=saldo,
            saldo_pendiente=round(cuota_fija, 2),
            dias_mora=0,
            interes_mora=0,
            total_cobro=round(cuota_fija, 2),
            estado='PENDIENTE'
        )

        db.session.add(cuota)

def ultimo_dia_mes(fecha):
    ultimo = calendar.monthrange(fecha.year, fecha.month)[1]
    return date(fecha.year, fecha.month, ultimo)

def obtener_tasa_periodo(anio, mes):
    tasa_periodo = TasaPeriodo.query.filter_by(anio=anio, mes=mes).first()

    if tasa_periodo:
        return tasa_periodo

    return ConfiguracionTasa.query.first()

def obtener_tasa_interes_variable(anio, tasa_inicial):
    tasa = TasaInteresVariable.query.filter_by(anio=anio).first()

    if tasa:
        return tasa.tasa_mensual

    return tasa_inicial

def actualizar_mora_credito(credito, fecha_corte=None):
    if isinstance(credito, int):
        credito = Credito.query.get_or_404(credito)

    if fecha_corte is None:
        fecha_corte = date.today()

    cuotas_credito = Cuota.query.filter_by(
        credito_id=credito.id
    ).order_by(Cuota.numero).all()

    for cuota in cuotas_credito:

        if cuota.estado in [ 'LIQUIDADA', 'REESTRUCTURADO']:
            continue
        
        fecha_vencimiento = cuota.fecha_pago.date() if isinstance(cuota.fecha_pago, datetime) else cuota.fecha_pago

        if cuota.estado == 'LIQUIDADA' :
            cuota.saldo_pendiente = 0
            cuota.dias_mora = 0
            cuota.interes_mora = 0
            cuota.total_cobro = 0
            continue

        pagos_activos = Pago.query.filter(
            Pago.cuota_id == cuota.id,
            Pago.activo == True,
            Pago.tipo_pago != 'ABONO_CAPITAL'
        ).all()

        total_pagado_activo = round(sum(p.valor or 0 for p in pagos_activos), 2)

        valor_cuota = round(cuota.valor_cuota or 0, 2)

        total_aplicado_cuota = round(sum(
            (p.valor_aplicado_interes or 0) + (p.valor_aplicado_capital or 0)
            for p in pagos_activos
        ), 2)

        total_mora_generada_historica = round(max(
            [p.mora_generada_al_pago or 0 for p in pagos_activos] or [0]
        ), 2)

        total_mora_pagada = round(sum(
            p.valor_aplicado_mora or 0
            for p in pagos_activos
        ), 2)

        mora_pendiente_historica = round(
            total_mora_generada_historica - total_mora_pagada,
            2
        )

        if mora_pendiente_historica < 0:
            mora_pendiente_historica = 0

        saldo_base = round(valor_cuota - total_aplicado_cuota, 2)

        if saldo_base <= 1:
            saldo_base = 0

        tasa = obtener_tasa_periodo(fecha_vencimiento.year, fecha_vencimiento.month)
        tasa_mensual = tasa.tasa_mensual if tasa else 0
        tasa_diaria = tasa.tasa_diaria if tasa else 0

        cuota.tasa_mora_mensual_cuota = tasa_mensual
        cuota.porcentaje_mora_aplicado = tasa_mensual

        if saldo_base <= 0:
            cuota.saldo_pendiente = 0

            if mora_pendiente_historica > 1:
                cuota.interes_mora = round(mora_pendiente_historica, 2)
                cuota.total_cobro = round(mora_pendiente_historica, 2)
                cuota.estado = 'EN MORA'

                pagos_con_mora = [
                    p for p in pagos_activos
                    if (p.mora_generada_al_pago or 0) > 0
                ]

                if pagos_con_mora:
                    cuota.dias_mora = max(
                        p.dias_mora_pagados or 0
                        for p in pagos_con_mora
                    )
                elif fecha_corte > fecha_vencimiento:
                    cuota.dias_mora = (fecha_corte - fecha_vencimiento).days
                else:
                    cuota.dias_mora = 0

            else:
                cuota.dias_mora = 0
                cuota.interes_mora = 0
                cuota.total_cobro = 0
                cuota.estado = 'PAGADA'

            continue

        cuota.saldo_pendiente = saldo_base

        if fecha_corte > fecha_vencimiento:
            # 1. Calcular los días transcurridos desde la fecha de vencimiento original
            dias_mora = (fecha_corte - fecha_vencimiento).days
            cuota.dias_mora = dias_mora
            
            # 2. Calcular la mora sobre el saldo pendiente residual
            interes_mora = saldo_base * tasa_diaria * dias_mora

            cuota.interes_mora = round(interes_mora + mora_pendiente_historica, 2)
            cuota.total_cobro = round(saldo_base + cuota.interes_mora, 2)
            
            # 3. Al estar vencida y con saldo pendiente, el estado DEBE ser EN MORA
            cuota.estado = 'EN MORA'
            
        else:
            cuota.dias_mora = 0
            cuota.interes_mora = round(mora_pendiente_historica, 2)
            cuota.total_cobro = round(saldo_base + cuota.interes_mora, 2)

            if cuota.interes_mora > 1:
                cuota.estado = 'EN MORA'
            elif total_pagado_activo > 0:
                cuota.estado = 'ABONO'
            else:
                cuota.estado = 'PENDIENTE'

def recalcular_cuotas_pendientes(credito, cuota_actual_numero, fecha_base):
    cuotas_futuras = Cuota.query.filter(
        Cuota.credito_id == credito.id,
        Cuota.numero > cuota_actual_numero
    ).order_by(Cuota.numero).all()

    if not cuotas_futuras:
        return

    def obtener_prepago_pago(pago):
        prepago = pago.valor_aplicado_prepago_capital or 0

        if prepago and prepago > 0:
            return round(prepago, 2)

        valor_pago = pago.valor or 0
        aplicado_interes = pago.valor_aplicado_interes or 0
        aplicado_capital = pago.valor_aplicado_capital or 0
        aplicado_mora = pago.valor_aplicado_mora or 0

        excedente = (
            valor_pago
            - aplicado_interes
            - aplicado_capital
            - aplicado_mora
        )

        if excedente > 0:
            return round(excedente, 2)

        return 0

    cuota_anterior = Cuota.query.filter(
        Cuota.credito_id == credito.id,
        Cuota.numero == cuota_actual_numero
    ).first()

    if cuota_anterior:
        saldo = round(cuota_anterior.saldo_restante or 0, 2)

        pagos_anterior = Pago.query.filter(
            Pago.cuota_id == cuota_anterior.id,
            Pago.activo == True,
            Pago.tipo_pago == 'PAGO_CUOTA'
        ).all()

        prepago_anterior = round(sum(
            obtener_prepago_pago(p)
            for p in pagos_anterior
        ), 2)

        saldo = round(saldo - prepago_anterior, 2)

        fecha_base_recalculo = (
            cuota_anterior.fecha_pago.date()
            if isinstance(cuota_anterior.fecha_pago, datetime)
            else cuota_anterior.fecha_pago
        )
    else:
        saldo = round(credito.monto_financiado or 0, 2)

        fecha_base_recalculo = (
            credito.fecha_creacion.date()
            if isinstance(credito.fecha_creacion, datetime)
            else credito.fecha_creacion
        )

    if saldo < 0:
        saldo = 0

    abonos_credito = AbonoCapital.query.filter_by(
        credito_id=credito.id,
        activo=True
    ).order_by(
        AbonoCapital.fecha.asc(),
        AbonoCapital.id.asc()
    ).all()

    abonos_aplicados = set()

    for abono in abonos_credito:
        fecha_abono = (
            abono.fecha.date()
            if isinstance(abono.fecha, datetime)
            else abono.fecha
        )

        if fecha_abono <= fecha_base_recalculo:
            abonos_aplicados.add(abono.id)

    tasa_credito = (credito.interes or 0) / 100

    config_tasa = ConfiguracionTasa.query.filter_by(
        nombre='TASA_MORA'
    ).first()

    fecha_creacion_credito = (
        credito.fecha_creacion.date()
        if isinstance(credito.fecha_creacion, datetime)
        else credito.fecha_creacion
    )

    dia_original = fecha_creacion_credito.day

    for cuota in cuotas_futuras:
        nueva_fecha = sumar_meses(
            fecha_creacion_credito,
            cuota.numero - 1,
            dia_fijo=dia_original
        )

        nueva_fecha_date = (
            nueva_fecha.date()
            if isinstance(nueva_fecha, datetime)
            else nueva_fecha
        )

        total_abonos_periodo = 0

        for abono in abonos_credito:
            fecha_abono = (
                abono.fecha.date()
                if isinstance(abono.fecha, datetime)
                else abono.fecha
            )

            if (
                abono.id not in abonos_aplicados
                and fecha_abono <= nueva_fecha_date
            ):
                total_abonos_periodo += round(abono.valor or 0, 2)
                abonos_aplicados.add(abono.id)

        saldo = round(saldo - total_abonos_periodo, 2)

        if saldo < 0:
            saldo = 0

        cuotas_restantes = max(
            credito.cuotas - cuota.numero + 1,
            1
        )

        valor_cuota = round(
            calcular_cuota(
                saldo,
                credito.interes,
                cuotas_restantes
            ),
            2
        )

        saldo_inicial = round(saldo, 2)

        interes_mes = round(
            saldo_inicial * tasa_credito,
            2
        )

        capital = round(
            valor_cuota - interes_mes,
            2
        )

        saldo_restante = round(
            saldo_inicial - capital,
            2
        )

        if saldo_restante < 0:
            capital = round(
                capital + saldo_restante,
                2
            )

            saldo_restante = 0

            valor_cuota = round(
                capital + interes_mes,
                2
            )

        pagos_cuota = Pago.query.filter(
            Pago.cuota_id == cuota.id,
            Pago.activo == True,
            Pago.tipo_pago == 'PAGO_CUOTA'
        ).all()

        prepago_cuota = round(sum(
            obtener_prepago_pago(p)
            for p in pagos_cuota
        ), 2)

        saldo_despues_prepago = round(
            saldo_restante - prepago_cuota,
            2
        )

        if saldo_despues_prepago < 0:
            saldo_despues_prepago = 0

        tasa_periodo = TasaPeriodo.query.filter_by(
            anio=nueva_fecha.year,
            mes=nueva_fecha.month
        ).first()

        cuota.fecha_pago = nueva_fecha
        cuota.saldo_inicial = saldo_inicial
        cuota.valor_cuota = valor_cuota
        cuota.capital = capital
        cuota.interes = interes_mes
        cuota.saldo_restante = saldo_restante

        if pagos_cuota:
            cuota.saldo_pendiente = 0
            cuota.dias_mora = 0
            cuota.interes_mora = 0
            cuota.total_cobro = 0
            cuota.estado = 'PAGADA'
        else:
            cuota.saldo_pendiente = valor_cuota
            cuota.dias_mora = 0
            cuota.interes_mora = 0
            cuota.total_cobro = valor_cuota
            cuota.estado = 'PENDIENTE'

        if tasa_periodo:
            cuota.tasa_mora_mensual_cuota = (
                tasa_periodo.tasa_mensual
            )
        elif config_tasa:
            cuota.tasa_mora_mensual_cuota = (
                config_tasa.tasa_mensual
            )
        else:
            cuota.tasa_mora_mensual_cuota = 0

        cuota.porcentaje_mora_aplicado = (
            cuota.tasa_mora_mensual_cuota
        )

        saldo = saldo_despues_prepago

    credito.saldo_actual = round(saldo, 2)

def obtener_tasa_credito_en_cuota(credito, numero_cuota, fecha_pago):
    cambio = CambioTasaInteresCredito.query.filter(
        CambioTasaInteresCredito.credito_id == credito.id,
        CambioTasaInteresCredito.numero_cuota <= numero_cuota
    ).order_by(CambioTasaInteresCredito.numero_cuota.desc()).first()

    if cambio:
        return cambio.tasa_nueva

    return credito.interes or 0

def recalcular_cuotas_variables_pendientes(credito, cuota_actual_numero, fecha_base):
    if not (credito.tipo_cuota == 'VARIABLE' and credito.tipo_interes == 'VARIABLE'):
        return

    cuotas_futuras = Cuota.query.filter(
        Cuota.credito_id == credito.id,
        Cuota.numero > cuota_actual_numero
    ).order_by(Cuota.numero.asc()).all()

    if not cuotas_futuras:
        return

    cuota_anterior = Cuota.query.filter(
        Cuota.credito_id == credito.id,
        Cuota.numero == cuota_actual_numero
    ).first()

    if cuota_anterior:
        saldo = round(cuota_anterior.saldo_restante or 0, 2)

        pagos_cuota_anterior = Pago.query.filter(
            Pago.cuota_id == cuota_anterior.id,
            Pago.activo == True,
            Pago.tipo_pago == 'PAGO_CUOTA'
        ).all()

        total_prepago_anterior = round(sum(
            p.valor_aplicado_prepago_capital or 0
            for p in pagos_cuota_anterior
        ), 2)

        saldo = round(saldo - total_prepago_anterior, 2)

        fecha_base_recalculo = (
            cuota_anterior.fecha_pago.date()
            if isinstance(cuota_anterior.fecha_pago, datetime)
            else cuota_anterior.fecha_pago
        )
    else:
        saldo = round(credito.monto_financiado or 0, 2)

        fecha_base_recalculo = (
            credito.fecha_creacion.date()
            if isinstance(credito.fecha_creacion, datetime)
            else credito.fecha_creacion
        )

    dia_original = credito.fecha_creacion.day

    abonos_credito = AbonoCapital.query.filter_by(
        credito_id=credito.id,
        activo=True
    ).order_by(AbonoCapital.fecha.asc(), AbonoCapital.id.asc()).all()

    abonos_aplicados = set()

    # Los abonos anteriores o iguales a la cuota base se consideran ya incluidos
    for abono in abonos_credito:
        fecha_abono = abono.fecha.date() if isinstance(abono.fecha, datetime) else abono.fecha

        if fecha_abono <= fecha_base_recalculo:
            abonos_aplicados.add(abono.id)

    for cuota in cuotas_futuras:
        fecha_pago = sumar_meses(
            credito.fecha_creacion,
            cuota.numero - 1,
            dia_fijo=dia_original
        )

        fecha_pago_date = fecha_pago.date() if isinstance(fecha_pago, datetime) else fecha_pago

        total_abonos_periodo = 0

        for abono in abonos_credito:
            fecha_abono = abono.fecha.date() if isinstance(abono.fecha, datetime) else abono.fecha

            if abono.id not in abonos_aplicados and fecha_abono <= fecha_pago_date:
                total_abonos_periodo += round(abono.valor or 0, 2)
                abonos_aplicados.add(abono.id)

        inyecciones_cuota = InyeccionCapital.query.filter_by(
            credito_id=credito.id,
            numero_cuota=cuota.numero
        ).all()

        adicion_capital = round(sum(
            i.valor or 0
            for i in inyecciones_cuota
        ), 2)

        saldo = round(saldo - total_abonos_periodo + adicion_capital, 2)

        if saldo < 0:
            saldo = 0

        cuotas_restantes = credito.cuotas - cuota.numero + 1

        tasa_mes = obtener_tasa_credito_en_cuota(
            credito,
            cuota.numero,
            fecha_pago
        )

        saldo_inicial = round(saldo, 2)
        interes_mes = round(saldo_inicial * (tasa_mes / 100), 2)
        capital = round(saldo_inicial / max(cuotas_restantes, 1), 2)
        valor_cuota = round(capital + interes_mes, 2)

        saldo = round(saldo_inicial - capital, 2)

        if saldo < 0:
            capital = round(capital + saldo, 2)
            saldo = 0
            valor_cuota = round(capital + interes_mes, 2)

        cuota.fecha_pago = fecha_pago
        cuota.saldo_inicial = saldo_inicial
        cuota.valor_cuota = valor_cuota
        cuota.capital = capital
        cuota.interes = interes_mes
        cuota.saldo_restante = saldo
        cuota.saldo_pendiente = valor_cuota
        cuota.dias_mora = 0
        cuota.interes_mora = 0
        cuota.total_cobro = valor_cuota
        cuota.estado = 'PENDIENTE'

    credito.saldo_actual = round(saldo, 2)

def procesar_abono_capital_interno(credito, fecha_pago_input, valor_pago, medio_pago, observacion="ABONO A CAPITAL POR EXCEDENTE"):
    fecha_pago_date = fecha_pago_input.date() if isinstance(fecha_pago_input, datetime) else fecha_pago_input
    fecha_pago_dt = datetime.combine(fecha_pago_date, datetime.min.time()) if isinstance(fecha_pago_input, date) and not isinstance(fecha_pago_input, datetime) else fecha_pago_input

    if valor_pago <= 0:
        return None

    saldo_real_credito = round(sum(
        cuota.capital or 0
        for cuota in Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.estado.in_(['PENDIENTE', 'EN MORA', 'ABONO'])
        ).all()
    ), 2)

    if credito.saldo_actual is None or credito.saldo_actual <= 0:
        credito.saldo_actual = saldo_real_credito
        db.session.flush()

    # Descontar del saldo actual del crédito
    credito.saldo_actual = round(max(credito.saldo_actual - valor_pago, 0), 2)

    cuotas_en_fecha = Cuota.query.filter(
        Cuota.credito_id == credito.id,
        Cuota.estado.in_(['PENDIENTE', 'EN MORA', 'ABONO'])
    ).order_by(Cuota.numero).all()

    cuota_referencia = None
    for cuota in cuotas_en_fecha:
        fecha_cuota = cuota.fecha_pago.date() if isinstance(cuota.fecha_pago, datetime) else cuota.fecha_pago
        if fecha_cuota > fecha_pago_date and cuota.estado in ['PENDIENTE', 'EN MORA', 'ABONO']:
            cuota_referencia = cuota
            break

    # Registrar la entidad AbonoCapital
    abono = AbonoCapital(
        credito_id=credito.id,
        fecha=fecha_pago_dt,
        valor=valor_pago,
        medio_pago=medio_pago,
        observacion=observacion
    )
    db.session.add(abono)
    db.session.flush()

    # Recalcular la amortización si hay cuotas futuras
    if cuota_referencia:
        if credito.tipo_cuota == 'VARIABLE' and credito.tipo_interes == 'VARIABLE':
            recalcular_cuotas_variables_pendientes(
                credito=credito,
                cuota_actual_numero=cuota_referencia.numero - 1,
                fecha_base=sumar_meses(cuota_referencia.fecha_pago, -1)
            )
        else:
            recalcular_cuotas_pendientes(
                credito=credito,
                cuota_actual_numero=cuota_referencia.numero - 1,
                fecha_base=sumar_meses(cuota_referencia.fecha_pago, -1)
            )

    db.session.expire_all()

    return abono

from datetime import datetime, date

def aplicar_pago_deuda_fecha(credito, fecha_pago, valor_pago, medio_pago, observacion="", numero_referencia="" ):
    # 0. Normalizar 'fecha_pago'
    if isinstance(fecha_pago, str):
        fecha_pago = datetime.strptime(fecha_pago, '%Y-%m-%d').date()
    elif isinstance(fecha_pago, datetime):
        fecha_pago = fecha_pago.date()

    # 1. Actualizar mora
    actualizar_mora_credito(credito, fecha_pago)
    db.session.flush()

    def obtener_fecha_cuota(c):
        if isinstance(c.fecha_pago, datetime):
            return c.fecha_pago.date()
        elif isinstance(c.fecha_pago, str):
            return datetime.strptime(c.fecha_pago[:10], '%Y-%m-%d').date()
        return c.fecha_pago

    # 2. Obtener cuotas activas
    todas_cuotas_pendientes = Cuota.query.filter(
        Cuota.credito_id == credito.id,
        Cuota.estado.in_(['PENDIENTE', 'EN MORA','ABONO'])
    ).order_by(Cuota.numero.asc()).all()

    cuotas_exigibles = [
        c for c in todas_cuotas_pendientes
        if obtener_fecha_cuota(c) <= fecha_pago
    ]

    restante = round(float(valor_pago), 2)

    ultima_cuota_procesada_numero = 0

    # ----------------------------------------------------------------------
    # FASE 1: PAGAR MORA Y CUOTAS VENCIDAS/EXIGIBLES
    # ----------------------------------------------------------------------
    pagos_creados_ids = []

    for idx, cuota in enumerate(cuotas_exigibles):
        if restante <= 0:
            break

        ultima_cuota_procesada_numero = cuota.numero
        dias_mora_al_pago = cuota.dias_mora or 0
        mora_generada_al_pago = round(cuota.interes_mora or 0, 2)
        saldo_pendiente_antes_pago = round(cuota.saldo_pendiente or 0, 2)
        total_exigible_al_pago = round(saldo_pendiente_antes_pago + mora_generada_al_pago, 2)

        pagos_previos_query = Pago.query.filter(
            Pago.cuota_id == cuota.id,
            Pago.activo == True
        )
        if hasattr(Pago, 'reversado'):
            pagos_previos_query = pagos_previos_query.filter(Pago.reversado == False)

        pagos_previos = pagos_previos_query.all()
        interes_ya_pagado = sum(p.valor_aplicado_interes or 0 for p in pagos_previos)

        valor_aplicado_mora = 0.0
        valor_aplicado_cuota = 0.0
        valor_aplicado_interes = 0.0
        valor_aplicado_capital = 0.0

        # Cubrir mora
        if cuota.interes_mora > 0 and restante > 0:
            aplicado_mora = min(restante, round(cuota.interes_mora, 2))
            cuota.interes_mora = round(cuota.interes_mora - aplicado_mora, 2)
            restante = round(restante - aplicado_mora, 2)
            valor_aplicado_mora = aplicado_mora

        # Cubrir cuota
        if cuota.saldo_pendiente > 0 and restante > 0:
            aplicado_cuota = min(restante, round(cuota.saldo_pendiente, 2))
            cuota.saldo_pendiente = round(cuota.saldo_pendiente - aplicado_cuota, 2)
            restante = round(restante - aplicado_cuota, 2)
            valor_aplicado_cuota = aplicado_cuota

            interes_total_cuota = round(cuota.interes or 0, 2)
            interes_pendiente_real = max(0, round(interes_total_cuota - interes_ya_pagado, 2))

            valor_aplicado_interes = min(valor_aplicado_cuota, interes_pendiente_real)
            valor_aplicado_capital = round(max(valor_aplicado_cuota - valor_aplicado_interes, 0), 2)

            # Restar capital pagado ordinario al saldo del crédito
            if valor_aplicado_capital > 0 and credito.saldo_actual:
                credito.saldo_actual = round(max(credito.saldo_actual - valor_aplicado_capital, 0), 2)

       # 3. Si es la última cuota exigible y AÚN SOBRA DINERO (Ej: los $8.563 de excedente)
        excedente_cuota = 0.0
        if restante > 0 and cuota == cuotas_exigibles[-1]:
            excedente_cuota = round(restante, 2)
            valor_aplicado_capital= round(valor_aplicado_capital + excedente_cuota, 2)

        cuota.saldo_pendiente = round(max(cuota.saldo_pendiente, 0), 2)
        cuota.interes_mora = round(max(cuota.interes_mora, 0), 2)
        cuota.total_cobro = round(cuota.saldo_pendiente + cuota.interes_mora, 2)

        if cuota.saldo_pendiente <= 0 and cuota.interes_mora <= 0:
            cuota.dias_mora = 0
            cuota.estado = 'PAGADA'
        else:
            cuota.estado = 'ABONO'

        monto_pago = round(valor_aplicado_cuota + valor_aplicado_mora +excedente_cuota, 2)
        
        if monto_pago > 0:
            ref_para_pago=numero_referencia if (idx==0 and numero_referencia) else None
            pago = Pago(
                cuota_id=cuota.id,
                fecha=datetime.combine(fecha_pago, datetime.min.time()),
                valor=monto_pago,
                medio_pago=medio_pago,
                tipo_pago='PAGO_DEUDA_FECHA',
                dias_mora_pagados=dias_mora_al_pago,
                mora_generada_al_pago=mora_generada_al_pago,
                saldo_pendiente_antes_pago=saldo_pendiente_antes_pago,
                total_exigible_al_pago=total_exigible_al_pago,
                valor_aplicado_interes=round(valor_aplicado_interes, 2),
                valor_aplicado_capital=round(valor_aplicado_capital, 2),
                valor_aplicado_mora=round(valor_aplicado_mora, 2),
                observacion=observacion if observacion else "Pago a fecha registrado",
                numero_referencia= ref_para_pago,
                activo=True
            )
            db.session.add(pago)
            db.session.flush()
            pagos_creados_ids.append(pago.id)

    # ----------------------------------------------------------------------
    # FASE 2: SI SOBRA DINERO -> APLICAR EXCEDENTE AL SALDO RESTANTE DE LA CUOTA ACTUAL
    # ----------------------------------------------------------------------
    if restante > 0:
        monto_excedente = round(restante, 2)

        # 1. Obtener la última cuota procesada/pagada
        cuota_actual = Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.numero == ultima_cuota_procesada_numero
        ).first()

        # 2. Descontar del saldo restante de la cuota actual
        if cuota_actual:
            if hasattr(cuota_actual, 'saldo_restante') and cuota_actual.saldo_restante:
                cuota_actual.saldo_restante = round(max(cuota_actual.saldo_restante - monto_excedente, 0), 2)

        # 3. Actualizar el saldo general del crédito
        if credito.saldo_actual:
            credito.saldo_actual = round(max(credito.saldo_actual - monto_excedente, 0), 2)

        db.session.flush()

        # 4. Disparar recálculo sobre las cuotas pendientes
        if getattr(credito, 'tipo_cuota', None) == 'VARIABLE' and getattr(credito, 'tipo_interes', None) == 'VARIABLE':
            recalcular_cuotas_variables_pendientes(
                credito=credito,
                cuota_actual_numero=ultima_cuota_procesada_numero,
                fecha_base=fecha_pago
            )
        else:
            recalcular_cuotas_pendientes(
                credito=credito,
                cuota_actual_numero=ultima_cuota_procesada_numero,
                fecha_base=fecha_pago
            )

    db.session.commit()
    db.session.expire_all()

    return pagos_creados_ids

from datetime import datetime, date

def calcular_componentes_liquidacion(credito, fecha_corte):
    todas_las_cuotas = Cuota.query.filter(
        Cuota.credito_id == credito.id
    ).order_by(Cuota.numero.asc()).all()

    if not todas_las_cuotas:
        return {
            'cuota_actual': None,
            'capital_insoluto': 0,
            'interes_corriente': 0,
            'total_mora': 0,
            'total_liquidacion': 0
        }

    f_corte = fecha_corte.date() if isinstance(fecha_corte, datetime) else fecha_corte

    # Primero actualizamos la mora de las cuotas a la fecha de corte
    actualizar_mora_credito(credito, f_corte)
    
    # Recargamos la lista de cuotas tras el cálculo de mora
    todas_las_cuotas = Cuota.query.filter(
        Cuota.credito_id == credito.id
    ).order_by(Cuota.numero.asc()).all()

    # ----------------------------------------------------------------------
    # 1. IDENTIFICAR LA CUOTA DE REFERENCIA
    # Buscamos la primera cuota que aún tenga saldo de cuota PENDIENTE (> 0).
    # Esto salta automáticamente las cuotas que ya pagaron capital/interés y
    # solo deben residuos de mora (como las cuotas 4 y 5).
    # ----------------------------------------------------------------------
    cuotas_con_saldo_pendiente = [
        c for c in todas_las_cuotas 
        if round(c.saldo_pendiente or 0, 2) > 0 and c.estado in ['PENDIENTE', 'EN MORA', 'ABONO']
    ]

    if cuotas_con_saldo_pendiente:
        cuota_referencia = cuotas_con_saldo_pendiente[0]  # Tomará la Cuota 6
    else:
        # Si todas las cuotas ya pagaron su cuota base (solo quedan moras sueltas), toma la última del crédito
        cuota_referencia = todas_las_cuotas[-1]

    # ----------------------------------------------------------------------
    # 2. CAPITAL INSOLUTO REAL
    # Suma estrictamente el saldo de capital restante de las cuotas no liquidadas
    # ----------------------------------------------------------------------
    capital_insoluto = 0.0
    for c in todas_las_cuotas:
        if c.estado in ['PENDIENTE', 'EN MORA', 'ABONO']:
            v_cuota = round(c.valor_cuota or 0, 2)
            s_pend = round(c.saldo_pendiente or 0, 2)
            i_curr = round(c.interes or 0, 2)
            
            # Capital base de esta cuota
            cap_orig_cuota = max(v_cuota - i_curr, 0)
            
            # Si no ha pagado la cuota, suma el capital de esta cuota
            if s_pend > 0:
                # Si el saldo pendiente es menor que el valor cuota (hubo abono parcial)
                abono_efectuado = max(v_cuota - s_pend, 0)
                cap_pendiente_cuota = max(cap_orig_cuota - max(abono_efectuado - i_curr, 0), 0)
                capital_insoluto += cap_pendiente_cuota

    capital_insoluto = round(capital_insoluto, 2)

    # ----------------------------------------------------------------------
    # 3. INTERÉS CORRIENTE (EVALUACIÓN DE CAUSACIÓN REAL DE MESES)
    # ----------------------------------------------------------------------
    interes_corriente_total = 0.0

    cuota_en_curso = next(
        (c for c in todas_las_cuotas if c.fecha_pago and 
         (c.fecha_pago.date() if isinstance(c.fecha_pago, datetime) else c.fecha_pago) >= f_corte 
         and c.estado in ['PENDIENTE', 'EN MORA', 'ABONO']),
        None
    )

    for c in todas_las_cuotas:
        f_pago = c.fecha_pago.date() if isinstance(c.fecha_pago, datetime) else c.fecha_pago
        if f_pago and c.estado in ['EN MORA', 'ABONO', 'PENDIENTE']:
            es_vencida = f_pago <= f_corte
            es_ciclo_actual = cuota_en_curso and c.numero == cuota_en_curso.numero

            if es_vencida or es_ciclo_actual:
                s_pend = round(c.saldo_pendiente or 0, 2)
                v_cuota = round(c.valor_cuota or 0, 2)
                i_corriente = round(c.interes or 0, 2)
                pago_recibido = max(v_cuota - s_pend, 0)
                if pago_recibido < i_corriente:
                    interes_corriente_total += (i_corriente - pago_recibido)

    interes_corriente_total = round(interes_corriente_total, 2)

    # ----------------------------------------------------------------------
    # 4. TOTAL MORA ACUMULADA
    # Suma la mora de TODAS las cuotas activas (incluye residuo de 4, 5 y la 6)
    # ----------------------------------------------------------------------
    total_mora = round(sum(
        round(c.interes_mora or 0, 2)
        for c in todas_las_cuotas
        if c.estado in ['PENDIENTE', 'EN MORA', 'ABONO'] and (c.interes_mora or 0) > 0
    ), 2)

    # ----------------------------------------------------------------------
    # 5. TOTAL LIQUIDACIÓN
    # ----------------------------------------------------------------------
    total_liquidacion = round(capital_insoluto + interes_corriente_total + total_mora, 2)

    return {
        'cuota_actual': cuota_referencia,
        'capital_insoluto': capital_insoluto,
        'interes_corriente': interes_corriente_total,
        'total_mora': total_mora,
        'total_liquidacion': total_liquidacion
    }

def generar_cuotas(credito_id, monto, interes, cuotas, fecha_base):
    saldo = round(monto, 2)
    tasa_credito = interes / 100
    cuota_fija = calcular_cuota(monto, interes, cuotas)

    config_tasa = ConfiguracionTasa.query.filter_by(nombre='TASA_MORA').first()

    for n in range(cuotas):
        saldo_inicial = round(saldo, 2)
        interes_mes = round(saldo_inicial * tasa_credito, 2)
        capital = round(cuota_fija - interes_mes, 2)
        saldo = round(saldo_inicial - capital, 2)

        if saldo < 0:
            saldo = 0

        fecha_pago = sumar_meses(fecha_base, n)

        tasa_periodo = TasaPeriodo.query.filter_by(
            anio=fecha_pago.year,
            mes=fecha_pago.month,
          
        ).first()

        nueva_cuota = Cuota(
            credito_id=credito_id,
            numero=n + 1,
            fecha_pago=fecha_pago,
            valor_cuota=cuota_fija,
            saldo_inicial=saldo_inicial,
            capital=capital,
            interes=interes_mes,
            saldo_restante=saldo,
            saldo_pendiente=cuota_fija,
            tasa_mora_mensual_cuota=tasa_periodo.tasa_mensual if tasa_periodo else config_tasa.tasa_mensual,
            dias_mora=0,
            interes_mora=0,
            total_cobro=cuota_fija,
            estado='PENDIENTE'
        )
        db.session.add(nueva_cuota)

def generar_cuotas_variables(credito_id, monto, interes_inicial, cuotas, fecha_base):
    saldo = round(monto, 2)
    dia_original = fecha_base.day

    for n in range(cuotas):
        numero_cuota = n + 1
        fecha_pago = sumar_meses(fecha_base, n, dia_fijo=dia_original)

        credito = Credito.query.get(credito_id)

        tasa_mes = obtener_tasa_interes_variable(
            fecha_pago.year,
            interes_inicial
        )

        inyecciones = InyeccionCapital.query.filter_by(
            credito_id=credito_id,
            numero_cuota=numero_cuota
        ).all()

        adicion_capital = round(sum(i.valor or 0 for i in inyecciones), 2)

        saldo_inicial = round(saldo + adicion_capital, 2)

        interes_mes = round(saldo_inicial * (tasa_mes / 100), 2)

        capital_base = round(saldo_inicial / max(cuotas - n, 1), 2)

        valor_cuota = round(capital_base + interes_mes, 2)

        saldo = round(saldo_inicial - capital_base, 2)

        if saldo < 0:
            capital_base = round(capital_base + saldo, 2)
            saldo = 0

        nueva_cuota = Cuota(
            credito_id=credito_id,
            numero=numero_cuota,
            fecha_pago=fecha_pago,
            valor_cuota=valor_cuota,
            saldo_inicial=saldo_inicial,
            capital=capital_base,
            interes=interes_mes,
            saldo_restante=saldo,
            saldo_pendiente=valor_cuota,
            tasa_mora_mensual_cuota=0,
            porcentaje_mora_aplicado=0,
            dias_mora=0,
            interes_mora=0,
            total_cobro=valor_cuota,
            estado='PENDIENTE'
        )

        db.session.add(nueva_cuota)

    if credito:
        credito.cuota_mensual = 0
        credito.saldo_actual = round(saldo, 2)

def construir_datos_reporte(anio_seleccionado, sede_seleccionada,mes_seleccionado):
    ...
    return {
        'resumen_general': resumen_general,
        'resumen_por_sede': resumen_por_sede,
        'resumen_mensual': resumen_mensual,
        'labels_sedes': labels_sedes,
        'saldo_actual_sedes': saldo_actual_sedes,
        'interes_causado_sedes': interes_causado_sedes,
        'interes_recaudado_sedes': interes_recaudado_sedes,
        'mora_causada_sedes': mora_causada_sedes,
        'mora_recaudada_sedes': mora_recaudada_sedes,
        'labels_meses': labels_meses,
        'interes_causado_meses': interes_causado_meses,
        'interes_recaudado_meses': interes_recaudado_meses,
        'mora_causada_meses': mora_causada_meses,
        'mora_recaudada_meses': mora_recaudada_meses,
    }

def numero_a_letras_es(n):
    unidades = (
        '', 'UNO', 'DOS', 'TRES', 'CUATRO', 'CINCO', 'SEIS', 'SIETE', 'OCHO', 'NUEVE'
    )
    decenas = (
        '', 'DIEZ', 'VEINTE', 'TREINTA', 'CUARENTA', 'CINCUENTA',
        'SESENTA', 'SETENTA', 'OCHENTA', 'NOVENTA'
    )
    especiales = {
        11: 'ONCE', 12: 'DOCE', 13: 'TRECE', 14: 'CATORCE', 15: 'QUINCE',
        16: 'DIECISEIS', 17: 'DIECISIETE', 18: 'DIECIOCHO', 19: 'DIECINUEVE',
        21: 'VEINTIUNO', 22: 'VEINTIDOS', 23: 'VEINTITRES', 24: 'VEINTICUATRO',
        25: 'VEINTICINCO', 26: 'VEINTISEIS', 27: 'VEINTISIETE',
        28: 'VEINTIOCHO', 29: 'VEINTINUEVE'
    }
    centenas = (
        '', 'CIENTO', 'DOSCIENTOS', 'TRESCIENTOS', 'CUATROCIENTOS',
        'QUINIENTOS', 'SEISCIENTOS', 'SETECIENTOS', 'OCHOCIENTOS', 'NOVECIENTOS'
    )

    def convertir_menor_100(num):
        if num < 10:
            return unidades[num]
        if num in especiales:
            return especiales[num]
        if num == 10:
            return 'DIEZ'
        if num < 20:
            return 'DIECI' + unidades[num - 10].lower().upper()
        if num == 20:
            return 'VEINTE'
        if num < 30:
            return especiales.get(num, 'VEINTI' + unidades[num - 20].lower().upper())
        d = num // 10
        u = num % 10
        if u == 0:
            return decenas[d]
        return f"{decenas[d]} Y {unidades[u]}"

    def convertir_menor_1000(num):
        if num == 0:
            return ''
        if num == 100:
            return 'CIEN'
        c = num // 100
        resto = num % 100
        if c == 0:
            return convertir_menor_100(resto)
        if resto == 0:
            return centenas[c]
        return f"{centenas[c]} {convertir_menor_100(resto)}"

    def convertir(num):
        if num == 0:
            return 'CERO'
        if num < 1000:
            return convertir_menor_1000(num)
        if num < 1000000:
            miles = num // 1000
            resto = num % 1000
            if miles == 1:
                texto_miles = 'MIL'
            else:
                texto_miles = f"{convertir_menor_1000(miles)} MIL"
            if resto == 0:
                return texto_miles
            return f"{texto_miles} {convertir_menor_1000(resto)}"
        millones = num // 1000000
        resto = num % 1000000
        if millones == 1:
            texto_millones = 'UN MILLON'
        else:
            texto_millones = f"{convertir(millones)} MILLONES"
        if resto == 0:
            return texto_millones
        return f"{texto_millones} {convertir(resto)}"

    entero = int(round(float(n or 0)))
    return convertir(entero)


def formatear_fecha_larga(fecha_obj):
    if not fecha_obj:
        return ''
    meses = {
        1: 'enero', 2: 'febrero', 3: 'marzo', 4: 'abril',
        5: 'mayo', 6: 'junio', 7: 'julio', 8: 'agosto',
        9: 'septiembre', 10: 'octubre', 11: 'noviembre', 12: 'diciembre'
    }
    return f"{fecha_obj.day} días del mes de {meses[fecha_obj.month]} del {fecha_obj.year}"


def fecha_a_ddmmyyyy(fecha_obj):
    if not fecha_obj:
        return ''
    return fecha_obj.strftime('%d/%m/%Y')


def obtener_fecha_credito_real(credito):
    if hasattr(credito, 'fecha_credito') and credito.fecha_credito:
        return credito.fecha_credito.date() if isinstance(credito.fecha_credito, datetime) else credito.fecha_credito
    if hasattr(credito, 'fecha_creacion') and credito.fecha_creacion:
        return credito.fecha_creacion.date() if isinstance(credito.fecha_creacion, datetime) else credito.fecha_creacion
    return date.today()


def obtener_primera_y_ultima_cuota(credito):
    cuotas = []
    if hasattr(credito, 'cuotas_rel') and credito.cuotas_rel:
        cuotas = sorted(credito.cuotas_rel, key=lambda c: c.numero)

    if not cuotas:
        return None, None, None

    primera = cuotas[0]
    ultima = cuotas[-1]

    fecha_inicio = primera.fecha_pago.date() if isinstance(primera.fecha_pago, datetime) else primera.fecha_pago
    fecha_final = ultima.fecha_pago.date() if isinstance(ultima.fecha_pago, datetime) else ultima.fecha_pago
    dia_pago = fecha_inicio.day if fecha_inicio else ''

    return fecha_inicio, fecha_final, dia_pago

def inicializar_sedes():
    sedes_base = ['IBAGUE', 'ESPINAL', 'GIRARDOT', 'CRV']

    for nombre in sedes_base:
        existe = Sede.query.filter_by(nombre=nombre).first()
        if not existe:
            db.session.add(Sede(nombre=nombre, activa=True))

    db.session.commit()


# 🧱 CREAR BD + USUARIO ADMIN

with app.app_context():
    db.create_all()
    inicializar_sedes()

with app.app_context():
    db.create_all()

    if not Usuario.query.filter_by(username='admin').first():
        nuevo = Usuario(username='admin', password='1234', rol='admin')
        db.session.add(nuevo)
        db.session.commit()

    if not ConfiguracionTasa.query.filter_by(nombre='TASA_MORA').first():
        tasa_anual = 25.52
        tasa_mensual = convertir_tasa_anual_a_mensual(tasa_anual)
        tasa_diaria = convertir_tasa_mensual_a_diaria(tasa_mensual)

        config = ConfiguracionTasa(
            nombre='TASA_MORA',
            tasa_anual=tasa_anual,
            tasa_mensual=tasa_mensual,
            tasa_diaria=tasa_diaria
        )
        db.session.add(config)
        db.session.commit()

# 🔐 LOGIN
@app.route('/')
def inicio():
    return redirect('/login')

@app.route('/login', methods=['GET', 'POST'])
def login():

    # LIMPIAR MENSAJES FLASH ACUMULADOS
    session.pop('_flashes', None)

    if request.method == 'POST':
        user = request.form['username']
        password = request.form['password']

        usuario = Usuario.query.filter_by(
            username=user
        ).first()

        if usuario and usuario.check_password(password):
            session['user'] = usuario.username
            session['rol'] = usuario.rol
            return redirect('/dashboard')

        else:
            flash("Usuario o contraseña incorrectos", "error")
            return redirect('/login')

    return render_template('login.html')

# DASHBOARD
@app.route('/crear_credito', methods=['GET', 'POST'])
def crear_credito():
    if 'user' not in session:
        return redirect('/login')

    sedes = Sede.query.filter_by(activa=True).order_by(Sede.nombre.asc()).all()

    # Función interna para obtener SIEMPRE el número más actualizado
    def obtener_siguiente_pagare():
        try:
            # Fuerza a leer el valor numérico máximo real sin importar el tipo de dato guardado antes
            ultimo_raw = db.session.query(
                func.max(cast(Credito.numero_pagare, db.Integer))
            ).scalar()
            ultimo = int(ultimo_raw) if ultimo_raw is not None else 0
        except Exception:
            ultimo = 0
        return max(ultimo + 1, 106)

    siguiente_pagare = obtener_siguiente_pagare()

    if request.method == 'POST':
        try:
            cliente = request.form['cliente'].strip()
            tipo_documento = request.form.get('tipo_documento', 'CC').strip()
            cedula_cliente = request.form.get('cedula_cliente', '').strip()
            telefono_1 = request.form.get('telefono_1', '').strip()
            telefono_2 = request.form.get('telefono_2', '').strip()
            prefijo_1 = request.form.get('prefijo_1', '').strip()
            prefijo_2 = request.form.get('prefijo_2', '').strip()
            direccion_cliente = request.form.get('direccion_cliente', '').strip()
            correo_cliente = request.form.get('correo_cliente', '').strip()

            # numero_pagare = request.form['numero_pagare'].strip()
            sede = request.form.get('sede', 'CRV')
            monto = limpiar_valor_moneda(request.form['monto'])
            interes = float(request.form['interes'])
            cuotas = int(request.form['cuotas'])
            fecha_credito = datetime.strptime(request.form['fecha_credito'], '%Y-%m-%d')

            tipo_cuota = request.form.get('tipo_cuota', 'FIJA')
            tipo_interes = request.form.get('tipo_interes', 'FIJO')
            permite_inyeccion = request.form.get('permite_inyeccion_capital', '').strip().upper() in ['SI', 'SÍ']

            tiene_codeudor = request.form.get('tiene_codeudor') == 'SI'

            codeudor_nombre = request.form.get('codeudor_nombre', '').strip() if tiene_codeudor else None
            codeudor_identificacion = request.form.get('codeudor_identificacion', '').strip() if tiene_codeudor else None
            codeudor_direccion = request.form.get('codeudor_direccion', '').strip() if tiene_codeudor else None
            codeudor_telefono = request.form.get('codeudor_telefono', '').strip() if tiene_codeudor else None
            codeudor_correo = request.form.get('codeudor_correo', '').strip() if tiene_codeudor else None

            abono_inicial_texto = request.form.get('abono_inicial', '').strip()
            abono_inicial = limpiar_valor_moneda(abono_inicial_texto) if abono_inicial_texto else 0

            monto_financiado = monto - abono_inicial

            if monto_financiado <= 0:
                flash("El monto financiado debe ser mayor que cero", "error")
                return render_template('crear_credito.html', sedes=sedes, siguiente_pagare=obtener_siguiente_pagare)

            cuota = calcular_cuota(monto_financiado, interes, cuotas)

            config_tasa = ConfiguracionTasa.query.filter_by(nombre='TASA_MORA').first()

            nuevo = Credito(
                #numero_pagare=siguiente_pagare,
                cliente=cliente,
                sede=sede,
                tipo_documento=tipo_documento,
                cedula_cliente=cedula_cliente,
                prefijo_1 = prefijo_1,
                telefono_1=telefono_1,
                prefijo_2= prefijo_2,
                telefono_2=telefono_2,
                direccion_cliente=direccion_cliente,
                correo_cliente=correo_cliente,
                tiene_codeudor=tiene_codeudor,
                codeudor_nombre=codeudor_nombre,
                codeudor_identificacion=codeudor_identificacion,
                codeudor_direccion=codeudor_direccion,
                codeudor_telefono=codeudor_telefono,
                codeudor_correo=codeudor_correo,
                monto=monto,
                abono_inicial=abono_inicial,
                monto_financiado=monto_financiado,
                saldo_actual=monto_financiado,
                interes=interes,
                cuotas=cuotas,
                cuota_mensual=cuota,
                tasa_mora_anual=config_tasa.tasa_anual,
                tasa_mora_mensual=config_tasa.tasa_mensual,
                tasa_mora_diaria=config_tasa.tasa_diaria,
                fecha_creacion=fecha_credito,
                tipo_cuota=tipo_cuota,
                tipo_interes=tipo_interes,
                permite_inyeccion_capital=permite_inyeccion
            )

            db.session.add(nuevo)
            db.session.commit()

            if tipo_cuota == 'VARIABLE':
                generar_cuotas_variables(
                    nuevo.id,
                    monto_financiado,
                    interes,
                    cuotas,
                    fecha_credito
                )
            else:
                generar_cuotas(
                    nuevo.id,
                    monto_financiado,
                    interes,
                    cuotas,
                    fecha_credito
                )
            db.session.commit()

            flash("Crédito creado correctamente", "success")
            return redirect(url_for('pagare_credito', credito_id=nuevo.id, desde='crear'))

        except Exception as e:
            db.session.rollback()
            flash(f"Error al guardar el crédito: {str(e)}", "error")
            return render_template('crear_credito.html', sedes=sedes, siguiente_pagare=obtener_siguiente_pagare)

    return render_template('crear_credito.html', sedes=sedes, siguiente_pagare=siguiente_pagare)

@app.route('/dashboard')
def dashboard():
    if 'user' not in session:
        return redirect('/login')

    rol = session.get('rol')
    usuario = session.get('user')

    resumen_sedes = []

    # Si el rol es  ADMIN tendra acceso a todas las sedes (VISUALIZA EL DASHBOARD COMPLETO)
    if rol == 'admin':
        sedes_db = Sede.query.filter_by(activa=True).order_by(Sede.nombre.asc()).all()
    else:
        # Si eL rol es SEDE solo tendra acceso a ver su propia sede
        sedes_db = Sede.query.filter(func.lower(Sede.nombre) == usuario, Sede.activa == True).all()

    #Estado de mora según la cantidad de meses de mora
    mora_amarillo=0
    mora_naranja=0
    mora_rojo=0

    total_creditos = 0
    creditos_en_mora = 0
    creditos_cancelados = 0
    creditos_al_dia = 0
    creditos_reestructurados = 0

    for sede_obj in sedes_db:
        sede = sede_obj.nombre

        creditos = Credito.query.filter_by(sede=sede).all()

        total = len(creditos)
        en_mora = 0
        cancelados = 0
        al_dia = 0
        reestructurados=0

        for credito in creditos:
            cuotas = Cuota.query.filter_by(credito_id=credito.id).all()

            if not cuotas:
                continue

            cuotas_en_mora=sum(1 for c in cuotas if c.estado == 'EN MORA')

            if cuotas_en_mora > 0:
                en_mora += 1
                if cuotas_en_mora == 1:
                    mora_amarillo += 1
                elif cuotas_en_mora ==2:
                    mora_naranja +=1
                else:
                    mora_rojo +=1

            elif all(c.estado in ['PAGADA', 'LIQUIDADA'] for c in cuotas):
                cancelados += 1
            elif all (c.estado in ['PENDIENTE', 'PAGADA', 'ABONO', 'AL DIA'] for c in cuotas):
                al_dia += 1
            else:
                 reestructurados+= 1

        resumen_sedes.append({
            'sede': sede,
            'total': total,
            'en_mora': en_mora,
            'cancelados': cancelados,
            'al_dia': al_dia,
            'reestructurados': reestructurados
        })

        total_creditos += total
        creditos_en_mora += en_mora
        creditos_cancelados += cancelados
        creditos_al_dia += al_dia
        creditos_reestructurados += reestructurados

    db.session.commit()

    response = make_response(render_template(
        'dashboard.html',
        resumen_sedes=resumen_sedes,
        total_creditos=total_creditos,
        creditos_en_mora=creditos_en_mora,
        creditos_cancelados=creditos_cancelados,
        creditos_al_dia=creditos_al_dia,
        creditos_reestructurados=creditos_reestructurados,
        mora_amarillo=mora_amarillo,
        mora_naranja=mora_naranja,
        mora_rojo=mora_rojo
    ))
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, public, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response

from flask import render_template, request, session, redirect
from sqlalchemy import func
from collections import defaultdict

@app.route('/creditos_en_mora')
def ver_creditos_en_mora():
    if 'user' not in session:
        return redirect('/login')

    rol = session.get('rol', '').lower()
    es_admin = (rol == 'admin')
    
    if not es_admin:
        sede_usuario = session.get('sede') or session.get('user', '')
        sede_filtro = sede_usuario
    else:
        sede_filtro = request.args.get('sede', 'TODAS')

    estado_filtro = request.args.get('estado', 'TODAS').strip().upper()

    # 1. Consulta única de créditos por sede
    query = Credito.query
    if not es_admin:
        query = query.filter(func.lower(Credito.sede) == sede_filtro.lower())
    elif sede_filtro and sede_filtro != 'TODAS':
        query = query.filter(func.lower(Credito.sede) == sede_filtro.lower())

    creditos_filtrados = query.all()
    if not creditos_filtrados:
        sedes_disponibles = Sede.query.filter_by(activa=True).all() if es_admin else []
        return render_template(
            'creditos_en_mora.html',
            resultados=[],
            sedes=sedes_disponibles,
            sede_seleccionada=sede_filtro,
            estado_seleccionado=estado_filtro,
            es_admin=es_admin
        )

    # 2. OPTIMIZACIÓN RAILWAY: Traer todas las cuotas en 1 sola consulta SQL
    ids_creditos = [cred.id for cred in creditos_filtrados]
    todas_cuotas = Cuota.query.filter(Cuota.credito_id.in_(ids_creditos)).all()

    # Agrupar cuotas por crédito en memoria
    cuotas_por_credito = defaultdict(list)
    for c in todas_cuotas:
        cuotas_por_credito[c.credito_id].append(c)

    resultado_lista = []

    for cred in creditos_filtrados:
        # Excluir créditos cancelados o finalizados
        estado_cred = str(getattr(cred, 'estado', '') or '').strip().upper()
        if estado_cred in ['CANCELADO', 'FINALIZADO', 'AL DIA', 'PAZ Y SALVO']:
            continue

        cuotas = cuotas_por_credito.get(cred.id, [])
        if not cuotas:
            continue

        # Normalizamos y filtramos STRICTAMENTE las cuotas con estado 'EN MORA'
        cuotas_en_mora = [c for c in cuotas if str(getattr(c, 'estado', '')).strip().upper() == 'EN MORA']
        cuotas_en_mora_count = len(cuotas_en_mora)

        if cuotas_en_mora_count == 0:
            continue  # Si no tiene cuotas en mora, ignorar

        # Clasificación según reglas de negocio
        if cuotas_en_mora_count == 1:
            subestado = '1 MES'
        elif cuotas_en_mora_count == 2:
            subestado = '2 MESES'
        else:
            subestado = '3 MESES'

        # Filtro por subestado selector (Soporta búsquedas de +3 Meses)
        if estado_filtro != 'TODAS':
            if estado_filtro in ['3 MESES', '+3 MESES', '3 MESES O MÁS', 'MAS DE 3 MESES']:
                if cuotas_en_mora_count < 3:
                    continue
            elif subestado != estado_filtro:
                continue

        # CORRECCIÓN CLAVE: Suma ÚNICAMENTE los valores de las cuotas en mora
        saldo_pendiente_total = sum(
            (getattr(c, 'total_cobro', None) or (getattr(c, 'valor_cuota', 0) + getattr(c, 'interes_mora', 0))) 
            for c in cuotas_en_mora
        )

        resultado_lista.append({
            'credito': cred,
            'cuotas_mora': cuotas_en_mora_count,
            'subestado': subestado,
            'total_cobro': saldo_pendiente_total,
            'cuotas': cuotas,                     # Lista completa para vista de crédito
            'cuotas_filtradas_mora': cuotas_en_mora # Lista de cuotas en mora para el modal
        })

    sedes_disponibles = Sede.query.filter_by(activa=True).all() if es_admin else []

    return render_template(
        'creditos_en_mora.html',
        resultados=resultado_lista,
        sedes=sedes_disponibles,
        sede_seleccionada=sede_filtro,
        estado_seleccionado=estado_filtro,
        es_admin=es_admin
    )

from collections import defaultdict
from sqlalchemy import text

@app.route('/creditos_en_mora/pdf')
def exportar_mora_pdf():
    if 'user' not in session:
        return redirect('/login')

    from reportlab.platypus import (
        SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image
    )
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape
    from reportlab.lib.units import inch
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    import os

    rol = session.get('rol', '').lower()
    es_admin = (rol == 'admin')
    hoy = date.today()

    # 1. OPTIMIZACIÓN BULK: Actualiza mora vencida en milisegundos (1 solo query)
    try:
        db.session.execute(text("""
            UPDATE cuota 
            SET estado = 'EN MORA' 
            WHERE fecha_pago < :hoy 
              AND estado IN ('PENDIENTE', 'ABONO')
        """), {'hoy': hoy})
        db.session.commit()
    except Exception:
        db.session.rollback()

    if not es_admin:
        sede_seleccionada = session.get('sede') or session.get('user', '')
    else:
        sede_seleccionada = request.args.get('sede', 'TODAS')

    estado_filtro = request.args.get('estado', 'TODAS')

    query = Credito.query
    if not es_admin:
        query = query.filter(func.lower(Credito.sede) == str(sede_seleccionada).lower())
    elif sede_seleccionada and sede_seleccionada != 'TODAS':
        query = query.filter(func.lower(Credito.sede) == str(sede_seleccionada).lower())

    creditos = query.order_by(Credito.cliente.asc()).all()
    credito_ids = [c.id for c in creditos]

    # 2. OPTIMIZACIÓN BATCH: Carga todas las cuotas de una sola vez y agrúpalas (Adiós N+1)
    cuotas_db = Cuota.query.filter(Cuota.credito_id.in_(credito_ids)).all() if credito_ids else []
    cuotas_por_credito = defaultdict(list)
    for c in cuotas_db:
        cuotas_por_credito[c.credito_id].append(c)

    meses_espanol = {
        1: 'enero', 2: 'febrero', 3: 'marzo', 4: 'abril',
        5: 'mayo', 6: 'junio', 7: 'julio', 8: 'agosto',
        9: 'septiembre', 10: 'octubre', 11: 'noviembre', 12: 'diciembre'
    }

    def formatear_fecha_texto(val):
        if not val:
            return 'N/A'
        dt = None
        if isinstance(val, datetime):
            dt = val.date()
        elif isinstance(val, date):
            dt = val
        elif isinstance(val, str):
            try:
                dt = datetime.strptime(val[:10], '%Y-%m-%d').date()
            except:
                return val
        if dt:
            return f"{dt.day} de {meses_espanol.get(dt.month, '')} de {dt.year}"
        return str(val)

    def forzar_2_lineas(text, max_len=28):
        if not text:
            return 'N/A'
        s = str(text).strip()
        if len(s) <= max_len:
            return s
        part1 = s[:max_len]
        part2 = s[max_len:]
        if len(part2) > max_len:
            part2 = part2[:max_len-3] + '...'
        return f"{part1}<br/>{part2}"

    styles = getSampleStyleSheet()
    azul = colors.HexColor("#0b2f4f")
    gris_claro = colors.HexColor("#f4f7fb")
    borde = colors.HexColor("#d9e2ec")

    titulo_style = ParagraphStyle("TituloCRV", parent=styles["Title"], fontSize=22, textColor=azul, alignment=TA_CENTER, spaceAfter=4)
    subtitulo_style = ParagraphStyle("SubtituloCRV", parent=styles["Normal"], fontSize=10, textColor=colors.HexColor("#334155"), alignment=TA_CENTER, spaceAfter=10)
    normal_style = ParagraphStyle("NormalCRV", parent=styles["Normal"], fontSize=8.5, textColor=colors.HexColor("#1f2937"), alignment=TA_LEFT)

    cell_p_left = ParagraphStyle("CPLeft", parent=styles["Normal"], fontSize=7, leading=9, textColor=colors.HexColor("#1f2937"), alignment=TA_LEFT)
    cell_p_center = ParagraphStyle("CPCenter", parent=styles["Normal"], fontSize=7, leading=9, textColor=colors.HexColor("#1f2937"), alignment=TA_CENTER)
    cell_p_right = ParagraphStyle("CPRight", parent=styles["Normal"], fontSize=7, leading=9, textColor=colors.HexColor("#1f2937"), alignment=TA_RIGHT)

    def p_left_2l(text, limit=28): return Paragraph(forzar_2_lineas(text, limit), cell_p_left)
    def p_left(text): return Paragraph(str(text or 'N/A'), cell_p_left)
    def p_center(text): return Paragraph(str(text or 'N/A'), cell_p_center)
    def p_right(text): return Paragraph(str(text or '0'), cell_p_right)

    filas_data = []
    total_monto_prestado = 0
    total_monto_pagado = 0
    total_interes_mora_gen = 0
    total_deuda_fecha_gen = 0

    for credito in creditos:
        cuotas = cuotas_por_credito.get(credito.id, [])
        if not cuotas:
            continue

        cuotas_mora = [c for c in cuotas if c.estado == 'EN MORA']
        if not cuotas_mora:
            continue

        meses_en_mora = len(cuotas_mora)
        subestado = '1 MES' if meses_en_mora == 1 else ('2 MESES' if meses_en_mora == 2 else '3 MESES')

        if estado_filtro != 'TODAS' and subestado != estado_filtro:
            continue

        cuota_ref = cuotas_mora[0] if cuotas_mora else cuotas[0]
        val_cuota_ref = cuota_ref.valor_cuota or 0 if cuota_ref else 0

        monto_prestado = credito.monto_financiado or 0
        monto_pagado = sum((c.valor_cuota or 0) - (c.saldo_pendiente or 0) -(c.interes or 0) for c in cuotas if c.estado in ['PAGADA', 'ABONO'])
        interes_mora = sum(c.interes_mora or 0 for c in cuotas_mora)
        
        deuda_fecha = sum(
            (c.saldo_pendiente or 0) + (c.interes_mora or 0.0)  
            for c in cuotas  
            if c.estado in ['PENDIENTE', 'EN MORA', 'ABONO']
            and ((c.fecha_pago.date() if isinstance(c.fecha_pago, datetime) else c.fecha_pago) <= hoy)
        )

        total_monto_prestado += monto_prestado
        total_monto_pagado += monto_pagado
        total_interes_mora_gen += interes_mora
        total_deuda_fecha_gen += deuda_fecha

        fecha_creacion_str = formatear_fecha_texto(getattr(credito, 'fecha_creacion', None))

        filas_data.append([
            p_center(credito.sede),
            p_left_2l(credito.cliente, limit=25),
            p_center(credito.cedula_cliente),
            p_center(credito.telefono_1),
            p_center(credito.telefono_2),
            p_left_2l(credito.direccion_cliente, limit=26),
            p_left_2l(credito.correo_cliente, limit=28),
            p_center(credito.numero_pagare),
            p_center(fecha_creacion_str),
            p_right(f"${monto_prestado:,.0f}"),
            p_right(f"${monto_pagado:,.0f}"),
            p_center(len(cuotas)),
            p_center(meses_en_mora),
            p_right(f"${val_cuota_ref:,.0f}"),
            p_right(f"${interes_mora:,.0f}"),
            p_right(f"${deuda_fecha:,.0f}")
        ])

    output = BytesIO()
    doc = SimpleDocTemplate(
        output,
        pagesize=landscape((17 * inch, 11 * inch)),
        rightMargin=20, leftMargin=20, topMargin=20, bottomMargin=20
    )

    elementos = []
    def agregar_encabezado():
        logo_path = os.path.join(app.static_folder, "logo.png") if app.static_folder else "logo.png"
        logo = Image(logo_path, width=95, height=58) if os.path.exists(logo_path) else ""
        empresa = Paragraph("""
            <b>CONSTRUCCIONES Y URBANIZACIONES S.A.S</b><br/>
            NIT: 901.527.083-2 | TEL: 311 414 5843<br/>
            AV. AMBALÁ N° 27-136 P3 - IBAGUÉ-TOLIMA
        """, normal_style)
        titulo = Paragraph("REPORTE DE CRÉDITOS EN MORA", titulo_style)
        subtitulo = Paragraph(f"Sede: {sede_seleccionada} | Estado de mora: {estado_filtro} | Fecha: {hoy.strftime('%Y-%m-%d')}", subtitulo_style)
        tabla_header = Table([[logo, [titulo, subtitulo], empresa]], colWidths=[140, 884, 160])
        tabla_header.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (0, 0), (0, 0), "LEFT"),
            ("ALIGN", (1, 0), (1, 0), "CENTER"),
            ("ALIGN", (2, 0), (2, 0), "RIGHT"),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ("LINEBELOW", (0, 0), (-1, -1), 1, borde),
        ]))
        elementos.append(tabla_header)
        elementos.append(Spacer(1, 12))

    agregar_encabezado()
    headers = [
        "Sede", "Cliente", "Cédula", "Tel. 1", "Tel. 2", "Dirección", "Correo", 
        "Pagaré", "Fecha Inicio Crédito", "Monto Prestado", "Monto Pagado", "Cuotas", 
        "Cuotas en Mora", "Valor Cuota", "Mora a la fecha", "Deuda a la Fecha"
    ]
    header_style = ParagraphStyle("HStyle", parent=styles["Normal"], fontSize=8, leading=11, textColor=colors.white, fontName="Helvetica-Bold", alignment=TA_CENTER)
    data = [[Paragraph(f"<b>{h}</b>", header_style) for h in headers]] + filas_data
    
    if filas_data:
        total_p_style = ParagraphStyle("TPStyle", parent=styles["Normal"], fontSize=8, leading=11, textColor=colors.HexColor("#0b2f4f"), fontName="Helvetica-Bold", alignment=TA_RIGHT)
        total_p_left = ParagraphStyle("TPStyleL", parent=total_p_style, alignment=TA_LEFT)
        data.append([
            Paragraph("<b>TOTALES</b>", total_p_left), "", "", "", "", "", "", "", "",
            Paragraph(f"<b>${total_monto_prestado:,.0f}</b>", total_p_style),
            Paragraph(f"<b>${total_monto_pagado:,.0f}</b>", total_p_style),
            "", "", "",
            Paragraph(f"<b>${total_interes_mora_gen:,.0f}</b>", total_p_style),
            Paragraph(f"<b>${total_deuda_fecha_gen:,.0f}</b>", total_p_style)
        ])

    col_widths = [40, 130, 60, 45, 45, 120, 130, 40, 95, 80, 80, 32, 32, 80, 68, 90]
    t = Table(data, repeatRows=1, colWidths=col_widths)
    estilo_tabla = [
        ("BACKGROUND", (0, 0), (-1, 0), azul),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.4, borde),
        ("BACKGROUND", (0, 1), (-1, -2), colors.white),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, gris_claro]),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    if filas_data:
        estilo_tabla.extend([
            ("SPAN", (0, -1), (8, -1)),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#D9EAF7")),
            ("ALIGN", (0, -1), (8, -1), "LEFT"),
        ])
    t.setStyle(TableStyle(estilo_tabla))
    elementos.append(t)
    doc.build(elementos)
    output.seek(0)

    clean_sede = str(sede_seleccionada).replace(' ', '_')
    return send_file(output, as_attachment=True, download_name=f'creditos_en_mora_{clean_sede}_{hoy.strftime("%Y-%m-%d")}.pdf', mimetype="application/pdf")


@app.route('/creditos_en_mora/excel')
def exportar_mora_excel():
    if 'user' not in session:
        return redirect('/login')

    rol = session.get('rol', '').lower()
    es_admin = (rol == 'admin')
    hoy = date.today()

    # Bulk update mora
    try:
        db.session.execute(text("""
            UPDATE cuota 
            SET estado = 'EN MORA' 
            WHERE fecha_pago < :hoy 
              AND estado IN ('PENDIENTE', 'ABONO')
        """), {'hoy': hoy})
        db.session.commit()
    except Exception:
        db.session.rollback()

    if not es_admin:
        sede_seleccionada = session.get('sede') or session.get('user', '')
    else:
        sede_seleccionada = request.args.get('sede', 'TODAS')

    estado_filtro = request.args.get('estado', 'TODAS')

    query = Credito.query
    if not es_admin:
        query = query.filter(func.lower(Credito.sede) == str(sede_seleccionada).lower())
    elif sede_seleccionada and sede_seleccionada != 'TODAS':
        query = query.filter(func.lower(Credito.sede) == str(sede_seleccionada).lower())

    creditos = query.order_by(Credito.cliente.asc()).all()
    credito_ids = [c.id for c in creditos]

    cuotas_db = Cuota.query.filter(Cuota.credito_id.in_(credito_ids)).all() if credito_ids else []
    cuotas_por_credito = defaultdict(list)
    for c in cuotas_db:
        cuotas_por_credito[c.credito_id].append(c)

    filas = []
    total_monto_prestado = 0
    total_monto_pagado = 0
    total_interes_mora_gen = 0
    total_deuda_fecha_gen = 0

    for credito in creditos:
        cuotas = cuotas_por_credito.get(credito.id, [])
        if not cuotas:
            continue

        cuotas_mora = [c for c in cuotas if c.estado == 'EN MORA']
        if not cuotas_mora:
            continue

        meses_en_mora = len(cuotas_mora)
        subestado = '1 MES' if meses_en_mora == 1 else ('2 MESES' if meses_en_mora == 2 else '3 MESES')

        if estado_filtro != 'TODAS' and subestado != estado_filtro:
            continue

        cuota_ref = cuotas_mora[0] if cuotas_mora else cuotas[0]
        val_cuota_ref = cuota_ref.valor_cuota or 0 if cuota_ref else 0

        monto_prestado = credito.monto_financiado or 0
        monto_pagado = sum((c.valor_cuota or 0) - (c.saldo_pendiente or 0) - (c.interes or 0) for c in cuotas if c.estado in ['PAGADA', 'ABONO'])
        interes_mora = sum(c.interes_mora or 0 for c in cuotas_mora)
        
        deuda_fecha = sum(
            (c.saldo_pendiente or 0) + (c.interes_mora or 0)  
            for c in cuotas  
            if c.estado in ['PENDIENTE', 'EN MORA', 'ABONO']
            and ((c.fecha_pago.date() if isinstance(c.fecha_pago, datetime) else c.fecha_pago) <= hoy)
        )

        total_monto_prestado += monto_prestado
        total_monto_pagado += monto_pagado
        total_interes_mora_gen += interes_mora
        total_deuda_fecha_gen += deuda_fecha

        fecha_creacion_str = credito.fecha_creacion.strftime('%Y-%m-%d') if getattr(credito, 'fecha_creacion', None) and hasattr(credito.fecha_creacion, 'strftime') else str(getattr(credito, 'fecha_creacion', '') or '')

        filas.append({
            'Sede': credito.sede,
            'Cliente': credito.cliente,
            'Cédula': credito.cedula_cliente,
            'Teléfono 1': credito.telefono_1 or 'N/A',
            'Teléfono 2': credito.telefono_2 or 'N/A',
            'Dirección': credito.direccion_cliente or 'N/A',
            'Correo': credito.correo_cliente or 'N/A',
            'N° Pagaré': credito.numero_pagare,
            'Fecha Inicio Crédito': fecha_creacion_str,
            'Monto Prestado': monto_prestado,
            'Monto Pagado': monto_pagado,
            'N° Cuotas': len(cuotas),
            'Meses en Mora': meses_en_mora,
            'Valor Cuota': val_cuota_ref,
            'Mora a la fecha': round(interes_mora, 2),
            'Deuda a la Fecha': round(deuda_fecha, 2)
        })

    wb = Workbook()
    ws = wb.active
    ws.title = "Créditos en Mora"

    fill_header = PatternFill("solid", fgColor="1F4E78")
    fill_total = PatternFill("solid", fgColor="D9EAF7")
    font_white = Font(color="FFFFFF", bold=True)
    font_bold = Font(bold=True)
    center = Alignment(horizontal="center", vertical="center")

    filtro_texto_extra = f" - Sede: {sede_seleccionada}"
    filtro_texto_extra += f" - Rango: {estado_filtro} mes(es) de mora" if estado_filtro and estado_filtro != 'TODAS' else " - Todos los meses de mora"

    ws["A1"] = f"Reporte Detallado de Créditos en Mora{filtro_texto_extra}"
    ws["A1"].font = Font(bold=True, size=13)

    headers = [
        "Sede", "Cliente", "Cédula", "Teléfono 1", "Teléfono 2", "Dirección", "Correo", 
        "N° Pagaré", "Fecha Inicio Crédito", "Monto Prestado", "Monto Pagado", "N° Cuotas",  
        "Meses en Mora", "Valor Cuota",  "Mora a la fecha", "Deuda a la Fecha"
    ]
    
    ws.row_dimensions[3].height = 24
    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=3, column=col_idx, value=header)
        cell.fill = fill_header
        cell.font = font_white
        cell.alignment = center

    for item in filas:
        ws.append([
            item['Sede'], item['Cliente'], item['Cédula'], item['Teléfono 1'], item['Teléfono 2'],
            item['Dirección'], item['Correo'], item['N° Pagaré'], item['Fecha Inicio Crédito'],
            item['Monto Prestado'], item['Monto Pagado'], item['N° Cuotas'],
            item['Meses en Mora'], item['Valor Cuota'],
            item['Mora a la fecha'], item['Deuda a la Fecha']
        ])

    ws.append([
        "TOTALES", "", "", "", "", "", "", "", "",
        total_monto_prestado, total_monto_pagado, "", "", "",
        total_interes_mora_gen, total_deuda_fecha_gen
    ])

    for row in ws.iter_rows(min_row=4, min_col=1, max_row=ws.max_row, max_col=16):
        for idx, cell in enumerate(row, start=1):
            if idx in [10, 11, 14, 15, 16] and isinstance(cell.value, (int, float)):
                cell.number_format = '$ #,##0'

    last_row = ws.max_row
    for col in range(1, len(headers) + 1):
        cell = ws.cell(row=last_row, column=col)
        cell.font = font_bold
        cell.fill = fill_total

    for col in ws.columns:
        max_length = 0
        col_letter = col[0].column_letter
        for cell in col:
            try:
                if cell.value:
                    max_length = max(max_length, len(str(cell.value)))
            except:
                pass
        ws.column_dimensions[col_letter].width = min(max_length + 4, 30)

    output = BytesIO()
    wb.save(output)
    output.seek(0)

    return send_file(
        output,
        download_name=f'creditos_en_mora_{sede_seleccionada}_{hoy.strftime("%Y-%m-%d")}.xlsx',
        as_attachment=True,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

from sqlalchemy import exists

@app.route('/creditos_cancelados_resumen')
def ver_creditos_cancelados_resumen():
    if 'user' not in session:
        return redirect('/login')

    rol = session.get('rol', '').lower()
    es_admin = (rol == 'admin')
    sede_usuario = session.get('sede') or session.get('user', '')

    if not es_admin:
        sede_filtro = sede_usuario
    else:
        sede_filtro = request.args.get('sede', 'TODAS')

    # Subconsulta 1: El crédito debe tener al menos una cuota
    subq_tiene_cuotas = exists().where(Cuota.credito_id == Credito.id)

    # Subconsulta 2: NO debe existir ninguna cuota que NO esté PAGADA o LIQUIDADA
    subq_cuotas_pendientes = exists().where(
        (Cuota.credito_id == Credito.id) &
        (~Cuota.estado.in_(['PAGADA', 'LIQUIDADA']))
    )

    # Construir consulta principal directamente en DB
    query = Credito.query.filter(
        subq_tiene_cuotas,
        ~subq_cuotas_pendientes
    )

    # Aplicar filtro de sede
    if not es_admin:
        query = query.filter(func.lower(Credito.sede) == sede_filtro.lower())
    elif sede_filtro and sede_filtro != 'TODAS':
        query = query.filter(func.lower(Credito.sede) == sede_filtro.lower())

    creditos_filtrados = query.all()

    # Ordenar por nombre de cliente de forma segura en memoria (si ya son pocos filtrados)
    creditos_filtrados.sort(key=lambda x: (getattr(x, 'cliente', '') or '').lower())

    sedes_disponibles = Sede.query.filter_by(activa=True).all() if es_admin else []
    
    valor_total = 0
    for c in creditos_filtrados:
        inyecciones = sum(i.valor for i in c.inyecciones_capital) if c.inyecciones_capital else 0
        c.monto_individual = (c.monto_financiado or 0) + inyecciones
        valor_total += c.monto_individual

    return render_template(
        'creditos_cancelados_resumen.html',
        creditos=creditos_filtrados,
        sedes=sedes_disponibles,
        sede_seleccionada=sede_filtro,
        es_admin=es_admin,
        valor_total=valor_total
    )

from flask import render_template, request, session, redirect
from sqlalchemy import exists, func

@app.route('/creditos_reestructurados_resumen')
def ver_creditos_reestructurados_resumen():
    if 'user' not in session:
        return redirect('/login')

    rol = session.get('rol', '').lower()
    es_admin = (rol == 'admin')
    sede_usuario = session.get('sede') or session.get('user', '')

    if not es_admin:
        sede_filtro = sede_usuario
    else:
        sede_filtro = request.args.get('sede', 'TODAS')

    # Subconsulta 1: El crédito debe tener al menos una cuota
    subq_tiene_cuotas = exists().where(Cuota.credito_id == Credito.id)

    # Subconsulta 2: Verificar si el crédito tiene al menos una cuota con estado 'REESTRUCTURADO'
    subq_cuota_reestructurada = exists().where(
        (Cuota.credito_id == Credito.id) &
        (func.upper(Cuota.estado) == 'REESTRUCTURADO')
    )

    # Consulta principal en SQL
    query = Credito.query.filter(
        subq_tiene_cuotas,
        subq_cuota_reestructurada
    )

    # Aplicar filtro por sede
    if not es_admin:
        query = query.filter(func.lower(Credito.sede) == sede_filtro.lower())
    elif sede_filtro and sede_filtro != 'TODAS':
        query = query.filter(func.lower(Credito.sede) == sede_filtro.lower())

    creditos_filtrados = query.all()

    # Cargar inyecciones de capital en memoria para calcular el total sin consultas N+1
    sedes_disponibles = Sede.query.filter_by(activa=True).all() if es_admin else []
    
    valor_total = 0
    for c in creditos_filtrados:
        inyecciones = sum(i.valor for i in c.inyecciones_capital) if getattr(c, 'inyecciones_capital', None) else 0
        c.monto_individual = (c.monto_financiado or 0) + inyecciones
        valor_total += c.monto_individual

    # Ordenar por nombre de cliente de forma segura en memoria
    creditos_filtrados.sort(key=lambda x: (getattr(x, 'cliente', '') or '').lower())

    return render_template(
        'creditos_reestructurados_resumen.html',
        creditos=creditos_filtrados,
        sedes=sedes_disponibles,
        sede_seleccionada=sede_filtro,
        es_admin=es_admin,
        valor_total=valor_total
    )

from collections import defaultdict
from datetime import datetime
from sqlalchemy import func

@app.route('/ver_creditos_dia_resumen')
def ver_creditos_dia_resumen():
    if 'user' not in session:
        return redirect('/login')

    rol = session.get('rol', '').lower()
    es_admin = (rol == 'admin')
    sede_usuario = session.get('sede') or session.get('user', '')

    if not es_admin:
        sede_filtro = sede_usuario
    else:
        sede_filtro = request.args.get('sede', 'TODAS')

    hoy = date.today()

    # Filtrar base de créditos por sede
    query = Credito.query
    if not es_admin:
        query = query.filter(func.lower(Credito.sede) == str(sede_filtro).lower())
    elif sede_filtro and sede_filtro != 'TODAS':
        query = query.filter(func.lower(Credito.sede) == str(sede_filtro).lower())

    creditos = query.order_by(Credito.fecha_creacion.desc()).all()
    resumen_creditos = []

    if not creditos:
        sedes_disponibles = Sede.query.filter_by(activa=True).all() if es_admin else []
        return render_template(
            'creditos_al_dia_resumen.html',
            resumen_creditos=[],
            sedes=sedes_disponibles,
            sede_seleccionada=sede_filtro,
            es_admin=es_admin
        )

    credito_ids = [c.id for c in creditos]

    # Cargar cuotas en lote para evitar N+1 queries
    todas_cuotas = Cuota.query.filter(Cuota.credito_id.in_(credito_ids)).all()
    cuotas_por_credito = defaultdict(list)
    for c in todas_cuotas:
        cuotas_por_credito[c.credito_id].append(c)

    def obtener_fecha_pago(cuota):
        fp = cuota.fecha_pago
        return fp.date() if isinstance(fp, datetime) else fp

    for credito in creditos:
        cuotas = cuotas_por_credito.get(credito.id, [])
        if not cuotas:
            continue

        if any(c.estado == 'REESTRUCTURADO' for c in cuotas):
            continue

        if all(c.estado in ['PAGADA', 'LIQUIDADA'] for c in cuotas):
            continue

        tiene_mora = any(
            c.estado == 'EN MORA' or (
                obtener_fecha_pago(c) < hoy
                and ((c.saldo_pendiente or 0) > 0 or (c.interes_mora or 0) > 0)
            )
            for c in cuotas
        )
        if tiene_mora:
            continue

        deuda_a_la_fecha = sum(
            (c.saldo_pendiente or 0) + (c.interes_mora or 0)
            for c in cuotas
            if obtener_fecha_pago(c) <= hoy
            and c.estado not in ['PAGADA', 'LIQUIDADA']
        )
        if deuda_a_la_fecha > 0:
            continue

        tiene_cuotas_futuras = any(
            obtener_fecha_pago(c) > hoy
            for c in cuotas
        )
        estado_credito = 'AL DIA' if tiene_cuotas_futuras else 'AL DÍA'

        resumen_creditos.append({
            'credito': credito,
            'estado_credito': estado_credito,
            'saldo_actual_credito': deuda_a_la_fecha,
            'monto_total_calculado': credito.monto_financiado or 0
        })

    sedes_disponibles = Sede.query.filter_by(activa=True).all() if es_admin else []

    return render_template(
        'creditos_al_dia_resumen.html',
        resumen_creditos=resumen_creditos,
        sedes=sedes_disponibles,
        sede_seleccionada=sede_filtro,
        es_admin=es_admin
    )

@app.route('/creditos/<sede>')
def creditos_sede(sede):
    if 'user' not in session:
        return redirect('/login')

    sede = sede.strip().upper()

    return render_template(
        'creditos_sede.html',
        sede_actual=sede
    )

# 🚪 LOGOUT
@app.route('/logout')
def logout():
    session.clear()
    return redirect('/login')

@app.route('/ver_creditos/<sede>')
def ver_creditos(sede):
    if 'user' not in session:
        return redirect('/login')

    sede = sede.strip().upper()
    hoy = date.today()

    creditos = Credito.query.filter_by(
        sede=sede
    ).order_by(Credito.fecha_creacion.desc()).all()

    resumen_creditos = []

    for credito in creditos:
        #actualizar_mora_credito(credito, hoy)
        cuotas = Cuota.query.filter_by( credito_id=credito.id ).all()

        cuotas = Cuota.query.filter_by(credito_id=credito.id).order_by(Cuota.numero.asc()).all()

        if not cuotas:
            continue
        # Obtener la última cuota actualizada tras inyecciones
        ultima_cuota = cuotas[-1]
        valor_ultima_cuota = ultima_cuota.valor_cuota or 0

        es_reestructurado= any(c.estado == 'REESTRUCTURADO' for c in cuotas)

        if es_reestructurado:
            continue

        saldo_actual_credito = sum(
            (c.saldo_pendiente or 0) + (c.interes_mora or 0)
            for c in cuotas
            if c.estado not in ['PAGADA', 'LIQUIDADA' ]
        )

        # 1. Determinar si hay morosidad a la fecha actual
        tiene_mora = any(
            c.estado == 'EN MORA' or 
            (
                (c.fecha_pago.date() if isinstance(c.fecha_pago, datetime) else c.fecha_pago) < hoy 
                and ((c.saldo_pendiente or 0) > 0 or (c.interes_mora or 0) > 0)
            )
            for c in cuotas
        )

        # 2. Verificar si el crédito se pagó por adelantado (tiene cuotas en el futuro)
        tiene_cuotas_futuras = any(
            (c.fecha_pago.date() if isinstance(c.fecha_pago, datetime) else c.fecha_pago) > hoy
            for c in cuotas
        )

        if tiene_mora:
            estado_credito = 'EN MORA'
       
        elif tiene_cuotas_futuras:
            estado_credito = 'AL DIA'

        elif  all(c.estado in ['PAGADA', 'LIQUIDADA'] for c in cuotas):
            estado_credito ='CANCELADO'
        else:
            estado_credito = 'AL DÍA'

        if all(c.estado in ['PAGADA', 'LIQUIDADA'] for c in cuotas):
            continue

        if estado_credito == 'ADELANTADO':
            continue

        total_inyecciones = db.session.query(
            db.func.coalesce(
                db.func.sum(InyeccionCapital.valor),
                0
            )
        ).filter(
            InyeccionCapital.credito_id == credito.id
        ).scalar()

        credito.monto_total_con_inyecciones = (
            (credito.monto or 0) + (total_inyecciones or 0)
        )

        credito.monto_financiado_total = (
            (credito.monto_financiado or 0) + (total_inyecciones or 0)
        )

        resumen_creditos.append({
            'credito': credito,
            'estado_credito': estado_credito,
            'saldo_actual_credito': saldo_actual_credito,
            'valor_cuota': valor_ultima_cuota
            
        })

    db.session.commit()

    return render_template(
        'ver_creditos.html',
        resumen_creditos=resumen_creditos,
        sede_actual=sede
    )

@app.route('/ver_creditos_cancelados/<sede>')
def ver_creditos_cancelados(sede):
    if 'user' not in session:
        return redirect('/login')

    sede = sede.strip().upper()

    creditos = Credito.query.filter_by(sede=sede).order_by(Credito.fecha_creacion.desc()).all()
    hoy = date.today()

    resumen_creditos = []

    for credito in creditos:
        actualizar_mora_credito(credito, hoy)

        cuotas = Cuota.query.filter_by(credito_id=credito.id).all()

        if not cuotas:
            continue

        # SOLO mostrar créditos completamente terminados
        if not all(c.estado in ['PAGADA', 'LIQUIDADA'] for c in cuotas):
            continue

        estado_credito = 'CANCELADO'

        resumen_creditos.append({
            'credito': credito,
            'estado_credito': estado_credito
        })

    db.session.commit()

    return render_template(
        'ver_creditos_cancelados.html',
        resumen_creditos=resumen_creditos,
        sede_actual=sede
    )

@app.route('/ver_creditos_reestructurados/<sede>')
def ver_creditos_reestructurados(sede):
    if 'user' not in session:
        return redirect('/login')

    sede = sede.strip().upper()

    creditos = Credito.query.filter_by(
        sede=sede
    ).order_by(Credito.fecha_creacion.desc()).all()

    resumen_creditos = []

    for credito in creditos:
        cuotas = Cuota.query.filter_by(credito_id=credito.id).all()

        # Un crédito es REESTRUCTURADO si alguna de sus cuotas fue marcada así
        if any(c.estado == 'REESTRUCTURADO' for c in cuotas):
            saldo_actual_credito = sum(
                (c.saldo_pendiente or 0) + (c.interes_mora or 0)
                for c in cuotas
                if c.estado not in ['PAGADA', 'LIQUIDADA']
            )

            resumen_creditos.append({
                'credito': credito,
                'estado_credito': 'REESTRUCTURADO',
                'saldo_actual_credito': saldo_actual_credito
            })

    return render_template(
        'ver_creditos_reestructurados.html',
        resumen_creditos=resumen_creditos,
        sede_actual=sede
    )

# 1. Ruta para mostrar la pantalla de confirmación
@app.route('/formulario_reestructurar/<int:credito_id>')
def formulario_reestructurar(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)
    return render_template('formulario_reestructurar.html', credito=credito)


@app.route('/reestructurar_credito/<int:credito_id>', methods=['GET', 'POST'])
def reestructurar_credito(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)

    cuotas_activas = Cuota.query.filter(
        Cuota.credito_id == credito.id,
        Cuota.estado.in_(['PENDIENTE', 'EN MORA', 'ABONO'])
    ).order_by(Cuota.numero).all()

    if not cuotas_activas:
        return "Este crédito ya se encuentra liquidado o reestructurado"

    if request.method == 'POST':
        responsable = request.form.get('responsable', '').strip()
        observacion = request.form.get('observacion', '').strip()

        if not responsable or not observacion:
            flash('Todos los campos son obligatorios.', 'error')
            return redirect(url_for('reestructurar_credito', credito_id=credito.id))

        # Al igual que en la liquidación: congelamos cobros y cerramos los estados
        for cuota in cuotas_activas:
            cuota.saldo_pendiente = 0
            cuota.dias_mora = 0
            cuota.interes_mora = 0
            cuota.total_cobro = 0
            cuota.estado = 'REESTRUCTURADO'

        credito.saldo_actual = 0
        credito.cuota_mensual = 0

        # Guardar la observación del responsable
        nota_registro = f"REESTRUCTURADO por {responsable}: {observacion}"
        if hasattr(credito, 'observacion') and credito.observacion:
            credito.observacion += f" | {nota_registro}"
        elif hasattr(credito, 'observacion'):
            credito.observacion = nota_registro

        db.session.commit()

        flash('El crédito ha sido reestructurado con éxito.', 'success')
        return redirect(url_for('ver_creditos_reestructurados', sede=credito.sede))

    # --- GET ---
    actualizar_mora_credito(credito, datetime.utcnow().date())
    db.session.commit()

    return render_template(
        'formulario_reestructurar.html',
        credito=credito,
        cuotas_activas=cuotas_activas
    )

from flask import flash, redirect, url_for, session, request
from datetime import datetime

@app.route('/reversar_reestructuracion/<int:credito_id>', methods=['POST'])
def reversar_reestructuracion(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)

    # Buscar las cuotas reestructuradas pertenecientes a este crédito
    cuotas_reestructuradas = Cuota.query.filter(
        Cuota.credito_id == credito.id,
        Cuota.estado == 'REESTRUCTURADO'
    ).order_by(Cuota.numero).all()

    if not cuotas_reestructuradas:
        flash('No se encontraron cuotas reestructuradas en este crédito.', 'warning')
        return redirect(url_for('ver_creditos_reestructurados', sede=credito.sede))

    hoy = datetime.utcnow().date()
    saldo_acumulado = 0

    # Reactivar cuotas congeladas/reestructuradas
    for cuota in cuotas_reestructuradas:
        # Calcular/restaurar el saldo de la cuota (monto menos abonos previa)
        monto_cuota = getattr(cuota, 'monto', 0) or getattr(cuota, 'valor', 0) or getattr(cuota, 'valor_cuota', 0)
        monto_abonado = getattr(cuota, 'monto_abonado', 0) or getattr(cuota, 'abono', 0) or 0
        
        saldo_cuota = max(monto_cuota - monto_abonado, 0)
        cuota.saldo_pendiente = saldo_cuota
        cuota.total_cobro = saldo_cuota
        
        # Resetear mora si aplica
        cuota.dias_mora = 0
        cuota.interes_mora = 0

        # Evaluar la fecha de vencimiento para definir si pasa a EN MORA o PENDIENTE
        f_venc = getattr(cuota, 'fecha_vencimiento', None) or getattr(cuota, 'fecha', None)
        if hasattr(f_venc, 'date'):
            f_venc = f_venc.date()

        if f_venc and f_venc <= hoy:
            cuota.estado = 'EN MORA'
        else:
            cuota.estado = 'PENDIENTE'

        saldo_acumulado += saldo_cuota

    # Actualizar estado y saldo global del crédito
    if hasattr(credito, 'estado'):
        credito.estado = 'ACTIVO'

    credito.saldo_actual = saldo_acumulado

    # Registrar la traza en las observaciones
    usuario_actual = session.get('user', 'ADMIN')
    nota_registro = f"REVERSIÓN DE REESTRUCTURACIÓN por {usuario_actual} el {hoy.strftime('%d/%m/%Y')}"
    if hasattr(credito, 'observacion') and credito.observacion:
        credito.observacion += f" | {nota_registro}"
    elif hasattr(credito, 'observacion'):
        credito.observacion = nota_registro

    db.session.commit()

    # Si tu aplicación usa una función para recalcular moras e intereses:
    if 'actualizar_mora_credito' in globals():
        actualizar_mora_credito(credito, hoy)
        db.session.commit()

    flash(f'La reestructuración del crédito con pagaré #{credito.numero_pagare or credito.id} fue reversada exitosamente.', 'success')
    return redirect(url_for('ver_creditos_reestructurados', sede=credito.sede))

@app.route('/ver_cuotas/<int:credito_id>')
def ver_cuotas(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)

    actualizar_mora_credito(credito)
    db.session.commit()

    cuotas = Cuota.query.filter_by(
        credito_id=credito_id
    ).order_by(Cuota.numero).all()

    pagos_por_cuota = {}
    ultimo_pago = None

    for cuota in cuotas:
        pagos = Pago.query.filter(
            Pago.cuota_id == cuota.id,
            Pago.tipo_pago != 'ABONO_CAPITAL'
        ).order_by(Pago.fecha).all()

        pagos_por_cuota[cuota.id] = pagos

        if pagos:
            ultimo_pago_cuota = pagos[-1]
            if ultimo_pago is None or ultimo_pago_cuota.fecha > ultimo_pago.fecha:
                ultimo_pago = ultimo_pago_cuota

    # ABONOS A CAPITAL SEPARADOS DE LOS PAGOS DE CUOTA
    abonos_capital = AbonoCapital.query.filter(
        AbonoCapital.credito_id == credito.id,
        AbonoCapital.activo == True,
        AbonoCapital.reversado == False
    ).order_by(
        AbonoCapital.fecha.asc(),
        AbonoCapital.id.asc()
    ).all()

    abonos_por_cuota = {cuota.id: [] for cuota in cuotas}
    cuotas_pendientes = [c for c in cuotas if c.estado in ['PENDIENTE', 'EN MORA', 'ABONO']]

    for abono in abonos_capital:
        if hasattr(abono, 'cuota_id') and abono.cuota_id in abonos_por_cuota:
            abonos_por_cuota[abono.cuota_id].append(abono)
        else:
            fecha_abono = abono.fecha.date() if isinstance(abono.fecha, datetime) else abono.fecha
            cuota_ubicada = next(
                (
                    c for c in cuotas
                    if (c.fecha_pago.date() if isinstance(c.fecha_pago, datetime) else c.fecha_pago) >= fecha_abono
                ),
                cuotas[-1] if cuotas else None
            )
            if cuota_ubicada:
                abonos_por_cuota[cuota_ubicada.id].append(abono)

    hoy = date.today()

    cuotas_exigibles_hoy = []
    for cuota in cuotas:
        fecha_cuota = cuota.fecha_pago.date() if isinstance(cuota.fecha_pago, datetime) else cuota.fecha_pago

        if cuota.estado in ['PENDIENTE', 'EN MORA'] and fecha_cuota <= hoy:
            cuotas_exigibles_hoy.append(cuota)

    cuota_pendiente_total = round(
        sum((cuota.saldo_pendiente or 0) for cuota in cuotas_exigibles_hoy),
        2
    )

    mora_total = round(
        sum((cuota.interes_mora or 0) for cuota in cuotas_exigibles_hoy),
        2
    )

    deuda_total_fecha = round(cuota_pendiente_total + mora_total, 2)

    if any(c.estado == 'EN MORA' for c in cuotas):
        estado_credito = 'EN MORA'
    elif all(c.estado in ['PAGADA', 'LIQUIDADA'] for c in cuotas):
        estado_credito = 'CANCELADO'
    else:
        estado_credito = 'AL DIA'

    esta_al_dia = deuda_total_fecha <= 0

    historial_tasas = CambioTasaInteresCredito.query.filter_by(
        credito_id=credito.id
    ).order_by(CambioTasaInteresCredito.numero_cuota.asc()).all()

    return render_template(
        'ver_cuotas.html',
        credito=credito,
        cuotas=cuotas,
        pagos_por_cuota=pagos_por_cuota,
        abonos_por_cuota=abonos_por_cuota,
        ultimo_pago=ultimo_pago,
        estado_credito=estado_credito,
        cuota_pendiente_total=cuota_pendiente_total,
        mora_total=mora_total,
        deuda_total_fecha=deuda_total_fecha,
        esta_al_dia=esta_al_dia,
        cuotas_exigibles_hoy=cuotas_exigibles_hoy,
        historial_tasas=historial_tasas
    )


@app.route('/pagar_cuota/<int:cuota_id>', methods=['GET', 'POST'])
def pagar_cuota(cuota_id):
    if 'user' not in session:
        return redirect('/login')

    cuota = Cuota.query.get_or_404(cuota_id)
    credito = Credito.query.get_or_404(cuota.credito_id)

    if request.method == 'POST':
        fecha_pago = datetime.strptime(request.form['fecha_pago'], '%Y-%m-%d').date()
        valor_pago = limpiar_valor_moneda(request.form['valor'])
        medio_pago = request.form['medio_pago']
        observacion = request.form.get('observacion', '').strip()
        numero_referencia = request.form.get('numero_referencia', '').strip()

        pago_duplicado = Pago.query.filter_by(numero_referencia=numero_referencia).first()
        if pago_duplicado:
            return f"Error: El número de referencia '{numero_referencia}' ya se encuentra registrado en otro pago. Por favor verifique el comprobante."

        if medio_pago == 'OTRO':
            medio_pago_otro = request.form.get('medio_pago_otro', '').strip()
            if not medio_pago_otro:
                return "Debes escribir el otro medio de pago"
            medio_pago = medio_pago_otro

        if valor_pago <= 0:
            return "El pago debe ser mayor que cero"

        actualizar_mora_credito(credito, fecha_pago)
        db.session.commit()

        cuota = Cuota.query.get_or_404(cuota_id)

        pagos_previos_cuota = Pago.query.filter(
            Pago.cuota_id == cuota.id,
            Pago.activo == True
        )
        if hasattr(Pago, 'reversado'):
            pagos_previos_cuota = pagos_previos_cuota.filter(Pago.reversado == False)
        
        pagos_previos = pagos_previos_cuota.all()
        interes_ya_pagado = sum(p.valor_aplicado_interes or 0 for p in pagos_previos)

        dias_mora_al_pago = cuota.dias_mora or 0
        mora_generada_al_pago = round(cuota.interes_mora or 0, 2)
        saldo_pendiente_antes_pago = round(cuota.saldo_pendiente or 0, 2)

        restante = round(valor_pago, 2)
        hubo_abono_extra_capital = False

        saldo_cuota_hoy = round(cuota.saldo_pendiente or 0, 2)
        mora_hoy = round(cuota.interes_mora or 0, 2)
        total_exigible = round(saldo_cuota_hoy + mora_hoy, 2)

        valor_aplicado_cuota = 0
        valor_aplicado_mora = 0
        valor_aplicado_prepago = 0
        valor_aplicado_interes = 0
        valor_aplicado_capital = 0

        # 1. CUBRIR PRIMERO LA MORA GENERADA
        if cuota.interes_mora > 0:
            aplicado_mora = min(restante, round(cuota.interes_mora, 2))
            valor_aplicado_mora = round(aplicado_mora, 2)
            cuota.interes_mora = round(cuota.interes_mora - aplicado_mora, 2)
            restante = round(restante - aplicado_mora, 2)

        # 2. APLICAR EL DINERO RESTANTE AL SALDO PENDIENTE DE LA CUOTA
        if restante > 0 and cuota.saldo_pendiente > 0:
            aplicado_cuota = min(restante, round(cuota.saldo_pendiente, 2))
            valor_aplicado_cuota = round(aplicado_cuota, 2)
            cuota.saldo_pendiente = round(cuota.saldo_pendiente - aplicado_cuota, 2)
            restante = round(restante - aplicado_cuota, 2)

           # Restamos el interés que YA se había pagado en abonos anteriores de esta cuota
            interes_total_cuota = round(cuota.interes or 0, 2)
            interes_pendiente_real = max(0, round(interes_total_cuota - interes_ya_pagado, 2))

            # Solo cobra el interés corriente restante (si interes_pendiente_real es 0, no cobrará nada de interés)
            valor_aplicado_interes = min(valor_aplicado_cuota, interes_pendiente_real)
            valor_aplicado_capital = round(
                max(valor_aplicado_cuota - valor_aplicado_interes, 0),
                2
            )

            if cuota.saldo_pendiente <= 0:
                cuota.saldo_pendiente = 0
                credito.saldo_actual = round(cuota.saldo_restante or 0, 2)

        # 3. SI AÚN SOBRA DINERO TRAS CUBRIR MORA Y CUOTA COMPLETA -> PREPAGO A CAPITAL
        if restante > 0:
            valor_aplicado_prepago = round(restante, 2)
            credito.saldo_actual = round((credito.saldo_actual or 0) - restante, 2)

            if credito.saldo_actual < 0:
                credito.saldo_actual = 0

            if valor_aplicado_prepago >= 1:
                hubo_abono_extra_capital = True

            restante = 0

        cuota.saldo_pendiente = round(max(cuota.saldo_pendiente, 0), 2)
        cuota.interes_mora = round(max(cuota.interes_mora, 0), 2)

        if cuota.saldo_pendiente <= 1:
            cuota.saldo_pendiente = 0

        if cuota.interes_mora <= 1:
            cuota.interes_mora = 0

        if cuota.saldo_pendiente <= 0 and cuota.interes_mora <= 0:
            cuota.saldo_pendiente = 0
            cuota.dias_mora = 0
            cuota.interes_mora = 0
            cuota.total_cobro = 0
            cuota.estado = 'PAGADA'

        elif cuota.saldo_pendiente <= 0 and cuota.interes_mora > 0:
            cuota.saldo_pendiente = 0
            cuota.total_cobro = round(cuota.interes_mora, 2)
            cuota.estado = 'EN MORA'

        else:
            cuota.total_cobro = round(cuota.saldo_pendiente + cuota.interes_mora, 2)
            if cuota.dias_mora > 0:
                cuota.estado = 'EN MORA'
            else:
                cuota.estado = 'ABONO'

        pago = Pago(
            cuota_id=cuota.id,
            fecha=fecha_pago,
            valor=valor_pago,
            medio_pago=medio_pago,
            valor_aplicado_interes=round(valor_aplicado_interes, 2),
            valor_aplicado_capital=round(valor_aplicado_capital, 2),
            valor_aplicado_mora=round(valor_aplicado_mora, 2),
            valor_aplicado_prepago_capital=round(valor_aplicado_prepago, 2),
            tipo_pago='PAGO_CUOTA',
            dias_mora_pagados=dias_mora_al_pago,
            mora_generada_al_pago=mora_generada_al_pago,
            saldo_pendiente_antes_pago=saldo_pendiente_antes_pago,
            total_exigible_al_pago=total_exigible,
            observacion=observacion if observacion else "Pago registrado en el sistema financiero",
            numero_referencia=numero_referencia,
            activo=True
        )

        db.session.add(pago)
        db.session.flush()

        if hubo_abono_extra_capital:
            if credito.tipo_cuota == 'VARIABLE' and credito.tipo_interes == 'VARIABLE':
                recalcular_cuotas_variables_pendientes(
                    credito=credito,
                    cuota_actual_numero=cuota.numero,
                    fecha_base=cuota.fecha_pago
                )
            else:
                recalcular_cuotas_pendientes(
                    credito=credito,
                    cuota_actual_numero=cuota.numero,
                    fecha_base=cuota.fecha_pago
                )

        actualizar_mora_credito(credito, fecha_pago)
        db.session.commit()

        siguiente_cuota = Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.numero > cuota.numero
        ).order_by(Cuota.numero.asc()).first()

        saldo_siguiente = siguiente_cuota.saldo_inicial if siguiente_cuota else 0

        resultado_correo = enviar_recibo_cuota_por_correo(pago_id=pago.id, mora_aplicada=pago.mora_generada_al_pago, saldo_pendiente=saldo_siguiente)
        flash(resultado_correo, 'estado_correo')

        db.session.refresh(credito)
        cuotas_pendientes = Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.estado.in_(['PENDIENTE', 'EN MORA', 'ABONO'])
        ).count()

        total_cuotas = Cuota.query.filter_by(credito_id=credito.id).count()
        cuotas_cerradas = Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.estado.in_(['LIQUIDADA', 'CANCELADO', 'PAGADA'])
        ).count()

        saldo_en_cero = float(getattr(credito, 'saldo_actual', 0) or 0) <= 0

        if saldo_en_cero and cuotas_pendientes == 0 and total_cuotas > 0 and cuotas_cerradas == total_cuotas:
            resultado_paz = enviar_paz_y_salvo_por_correo(credito.id)
            flash(resultado_paz, 'estado_paz_y_salvo')

        return redirect(url_for('ver_recibo_pago', pago_id=pago.id))

    # MODO GET
    fecha_param = request.args.get('fecha_pago')
    if fecha_param:
        fecha_evaluar = datetime.strptime(fecha_param, '%Y-%m-%d').date()
    else:
        fecha_evaluar = datetime.utcnow().date()

    actualizar_mora_credito(credito, fecha_evaluar)
    db.session.commit()

    cuota = Cuota.query.get_or_404(cuota_id)

    return render_template('pagar_cuota.html', cuota=cuota, fecha_seleccionada=fecha_evaluar.strftime('%Y-%m-%d'))


from flask import jsonify

@app.route('/api/verificar_referencia')
def verificar_referencia():
    ref = request.args.get('ref', '').strip()
    if not ref:
        return jsonify({'exists': False})
    
    # Busca si ya existe la referencia exacta
    pago_existente = Pago.query.filter_by(numero_referencia=ref).first()
    return jsonify({'exists': pago_existente is not None})



import os
import shutil
import traceback
from flask import render_template
from html2image import Html2Image
from flask_mail import Message
from smtplib import SMTPException, SMTPRecipientsRefused, SMTPResponseException

def get_html2image_instance():
    # Detectar el binario de Chromium instalado por Nixpacks
    chrome_bin = (
        shutil.which('chromium') 
        or shutil.which('chromium-browser') 
        or shutil.which('google-chrome')
        # --- Rutas de Linux / Railway (Producción) ---
        or (os.path.exists('/root/.nix-profile/bin/chromium') and '/root/.nix-profile/bin/chromium')
        or (os.path.exists('/usr/bin/chromium') and '/usr/bin/chromium')
        
        # --- Rutas típicas para Windows (Local) ---
        or (os.path.exists('C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe') and 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe')
        or (os.path.exists('C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe') and 'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe')
        or (os.path.exists(os.path.expanduser('~\\AppData\\Local\\Google\\Chrome\\Application\\chrome.exe')) and os.path.expanduser('~\\AppData\\Local\\Google\\Chrome\\Application\\chrome.exe'))
        # --- Rutas típicas para Mac (Local) ---
        or (os.path.exists('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome') and '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
    )

    if not chrome_bin:
        print("ERROR: No se encontró Chromium en el sistema.")
        return None

    try:
        return Html2Image(
            browser_executable=chrome_bin,
            custom_flags=[
                '--no-sandbox',
                '--disable-gpu',
                '--headless',
                '--disable-dev-shm-usage',
                '--disable-software-rasterizer',
                '--no-zygote',
                '--disable-remote-fonts',
                '--font-render-hinting=none'
            ],
            output_path='static/'
        )
    except Exception as e:
        print(f"Error al instanciar Html2Image: {e}")
        traceback.print_exc()
        return None

import base64
from sib_api_v3_sdk import ApiClient, Configuration, TransactionalEmailsApi, SendSmtpEmail, SendSmtpEmailAttachment
from sib_api_v3_sdk.rest import ApiException

def enviar_recibo_cuota_por_correo(pago_id, mora_aplicada=0, saldo_pendiente=0):
    ruta_imagen = None
    try:
        pago = Pago.query.get_or_404(pago_id)
        cuota = Cuota.query.get(pago.cuota_id) if pago.cuota_id else None
        
        credito = None
        if cuota and hasattr(cuota, 'credito_id'):
            credito = Credito.query.get(cuota.credito_id)
        elif hasattr(pago, 'credito_id') and pago.credito_id:
            credito = Credito.query.get(pago.credito_id)

        if credito:
            db.session.refresh(credito)
        if pago:
            db.session.refresh(pago)

        correo_cliente = getattr(credito, 'correo_cliente', None)

        if not correo_cliente or correo_cliente == 'No registrado':
            return {
                "exito": False, 
                "mensaje": "El cliente no cuenta con un correo electrónico registrado."
            }

        nombre_cliente = getattr(credito, 'cliente', 'Cliente')
        mora_aplicada = getattr(pago, 'mora_generada_al_pago', None) or getattr(cuota, 'mora_generada_al_pago', 0) or 0
        saldo_pendiente = saldo_pendiente if saldo_pendiente is not None else (getattr(credito, 'saldo_actual', 0) or 0)

        # 1. Renderizar HTML del recibo
        html_recibo = render_template(
            'recibo_pago.html', 
            pago=pago, 
            cuota=cuota, 
            credito=credito,
            mora_aplicada=mora_aplicada,
            saldo_pendiente_credito=saldo_pendiente
        )

        ruta_static_abs = os.path.abspath('static')
        html_final = html_recibo.replace('src="/static/', f'src="file:///{ruta_static_abs}/')
        html_final = html_final.replace('src="static/', f'src="file:///{ruta_static_abs}/')

        # 2. Generar imagen PNG
        os.makedirs('static', exist_ok=True)
        nombre_imagen = f"Recibo_Caja_{pago.id}.png"
        ruta_imagen = os.path.join('static', nombre_imagen)

        hti = get_html2image_instance()
        if not hti:
            return {
                "exito": False,
                "mensaje": "Error del servidor: No se pudo iniciar el generador de imágenes."
            }

        hti.screenshot(
            html_str=html_final,
            save_as=nombre_imagen,
            size=(1050, 750)
        )

        if not os.path.exists(ruta_imagen):
            return {
                "exito": False,
                "mensaje": "No se pudo generar la imagen del recibo."
            }

        # 3. Configurar la API de Brevo
        configuration = Configuration()
        configuration.api_key['api-key'] = current_app.config.get('BREVO_API_KEY')
        api_instance = TransactionalEmailsApi(ApiClient(configuration))

        # 4. Construir el correo con la imagen convertida en una sola línea limpia
        msg = SendSmtpEmail(
            to=[{"email": correo_cliente, "name": nombre_cliente}],
            cc=[{"email": "carteraconstructoracrv@hotmail.com", "name": "Cartera_CRV"}],
            reply_to={"email": "carteraconstructoracrv@hotmail.com"},
            subject=f"Comprobante de Caja- Pago Cuota Crédito",
            html_content=render_template(
                'correo_cliente.html',
                nombre_cliente=nombre_cliente,
                pago=pago,
                mora_aplicada=mora_aplicada,
                saldo_pendiente=saldo_pendiente
            ),
            sender={
                "name": "Financiera CRV", 
                "email": current_app.config.get('MAIL_DEFAULT_SENDER') or os.environ.get('MAIL_DEFAULT_SENDER')
            },
            attachment=[
                SendSmtpEmailAttachment(
                    content=base64.b64encode(open(ruta_imagen, 'rb').read()).decode('utf-8'),
                    name=f"Recibo_Caja_{pago.id}.png"
                )
            ]
        )
        
        # 5. Enviar mediante la API HTTP de Brevo
        try:
            api_instance.send_transac_email(msg)
            print("Correo enviado exitosamente vía API de Brevo.")
            return {
                "exito": True, 
                "mensaje": f"Comprobante enviado exitosamente al correo {correo_cliente}."
            }
        except ApiException as e:
            print(f"Error en la API de Brevo al enviar correo: {e}")
            return {
                "exito": False, 
                "mensaje": f"El pago se procesó, pero no se pudo enviar el correo vía API: {e}"
            }

    except Exception as e:
        print(f"ERROR AL ENVIAR EL CORREO: {str(e)}")
        traceback.print_exc()
        return {
            "exito": False, 
            "mensaje": f"No se pudo enviar el correo (Rebotado/Error): {str(e)}"
        }

    finally:
        if ruta_imagen and os.path.exists(ruta_imagen):
            os.remove(ruta_imagen)


@app.route('/pagar_deuda_fecha/<int:credito_id>', methods=['GET', 'POST'])
def pagar_deuda_fecha(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)

    if request.method == 'POST':
        # 1. Lee la fecha REAL de pago ingresada en el calendario
        fecha_pago = datetime.strptime(request.form['fecha_pago'], '%Y-%m-%d').date()
        valor_pago = limpiar_valor_moneda(request.form['valor'])
        medio_pago = request.form['medio_pago']
        observacion = request.form.get('observacion','').strip()
        numero_referencia= request.form.get('numero_referencia', '').strip()
        
        pago_duplicado = Pago.query.filter_by(numero_referencia=numero_referencia).first()
        if pago_duplicado:
            return f"Error: El número de referencia '{numero_referencia}' ya se encuentra registrado en otro pago. Por favor verifique el comprobante."
        

        if medio_pago == 'OTRO':
            medio_pago_otro = request.form.get('medio_pago_otro', '').strip()
            if not medio_pago_otro:
                return "Debes escribir el otro medio de pago"
            medio_pago = medio_pago_otro

        if valor_pago <= 0:
            return "El pago debe ser mayor que cero"

        # CAMBIO CLAVE: Actualiza la mora proyectada A LA FECHA SELECCIONADA, no a hoy
        actualizar_mora_credito(credito, fecha_pago)
        
        cuotas_post = Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.estado.in_(['PENDIENTE', 'EN MORA'])
        ).order_by(Cuota.numero).all()

        # Filtra cuotas vencidas/exigibles A LA FECHA EVALUADA  
        cuotas_exigibles_post = [
            c for c in cuotas_post
            if (c.fecha_pago.date() if isinstance(c.fecha_pago, datetime) else c.fecha_pago) <= fecha_pago
        ]
        cuota_pendiente_total = round(sum((c.saldo_pendiente or 0) for c in cuotas_exigibles_post), 2)
        mora_total = round(sum((c.interes_mora or 0) for c in cuotas_exigibles_post), 2)
        deuda_total_fecha = round(cuota_pendiente_total + mora_total, 2)

        # Se aplica el pago calculando mora a la FECHA REAL DE PAGO
        pagos_ids = aplicar_pago_deuda_fecha(
            credito=credito,
            fecha_pago=fecha_pago,
            valor_pago=valor_pago,
            medio_pago=medio_pago,
            observacion=observacion,
            numero_referencia=numero_referencia
        )
        db.session.commit()

        resultado_correo= enviar_recibo_deuda_por_correo(
            credito_id=credito.id, 
            pagos_ids=pagos_ids, 
            observacion_param=observacion)
        
        flash(resultado_correo, 'estado_correo')        

        if not pagos_ids:
            return redirect(f'/ver_cuotas/{credito.id}')

        ids_texto = ",".join(str(x) for x in pagos_ids)
        return redirect(url_for('ver_recibo_deuda_fecha', credito_id=credito.id, pagos=ids_texto))

    # --- MODO GET --- Lee la fecha seleccionada en la URL (si existe) o toma la fecha de hoy por defecto
    fecha_param = request.args.get('fecha_pago')
    if fecha_param:
        fecha_evaluar = datetime.strptime(fecha_param, '%Y-%m-%d').date()
    else:
        fecha_evaluar = datetime.utcnow().date()

    # CAMBIO CLAVE: Actualiza la mora proyectada A LA FECHA SELECCIONADA, no a hoy
    actualizar_mora_credito(credito, fecha_evaluar)

    cuotas = Cuota.query.filter(
        Cuota.credito_id == credito.id,
        Cuota.estado.in_(['PENDIENTE', 'EN MORA'])
    ).order_by(Cuota.numero).all()

    # Filtra cuotas vencidas/exigibles A LA FECHA EVALUADA
    cuotas_exigibles = [
        cuota for cuota in cuotas
        if (cuota.fecha_pago.date() if isinstance(cuota.fecha_pago, datetime) else cuota.fecha_pago) <= fecha_evaluar
    ]

    cuota_pendiente_total = round(sum((c.saldo_pendiente or 0) for c in cuotas_exigibles), 2)
    mora_total = round(sum((c.interes_mora or 0) for c in cuotas_exigibles), 2)
    deuda_total_fecha = round(cuota_pendiente_total + mora_total, 2)

    return render_template(
        'pagar_deuda_fecha.html',
        credito=credito,
        cuotas_exigibles_hoy=cuotas_exigibles,
        cuota_pendiente_total=cuota_pendiente_total,
        mora_total=mora_total,
        deuda_total_fecha=deuda_total_fecha,
        fecha_seleccionada=fecha_evaluar.strftime('%Y-%m-%d')
    )

def enviar_recibo_deuda_por_correo(credito_id, pagos_ids, observacion_param=""):
    ruta_imagen = None
    try:
        credito = Credito.query.get_or_404(credito_id)
        db.session.refresh(credito)
        
        # Limpiar y convertir IDs de pagos
        ids_limpios = []
        if pagos_ids:
            if isinstance(pagos_ids, str):
                ids_limpios = [int(x.strip()) for x in pagos_ids.split(',') if x.strip().isdigit()]
            elif isinstance(pagos_ids, (list, tuple)):
                ids_limpios = [int(x) for x in pagos_ids if str(x).isdigit()]

        pagos = Pago.query.filter(Pago.id.in_(ids_limpios)).all() if ids_limpios else []
        
        # Construir exactamente las filas que espera recibo_deuda_fecha.html
        filas_recibo = []
        for p in pagos:
            filas_recibo.append({
                'cuota_numero': p.cuota.numero if getattr(p, 'cuota', None) else 'N/A',
                'valor_cuota': getattr(p, 'saldo_pendiente_antes_pago', 0) or 0,
                'mora_aplicada': getattr(p, 'valor_aplicado_mora', 0) or 0,
                'valor_pagado': getattr(p, 'valor', 0) or 0
            })
        
        total_pagado_calc = sum(float(p.valor or 0) for p in pagos)
        mora_total_calc = sum(float(p.valor_aplicado_mora or 0) for p in pagos)

        correo_cliente = getattr(credito, 'correo_cliente', None)
        if not correo_cliente or correo_cliente == 'No registrado':
            return {
                "exito": False, 
                "mensaje": "El cliente no cuenta con un correo electrónico registrado."
            }

        nombre_cliente = getattr(credito, 'cliente', 'Cliente')

        # Obtener el saldo real de capital pendiente desde la primera cuota abierta
        primera_cuota_abierta = Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.estado.notin_(['PAGADA', 'LIQUIDADA', 'CANCELADA']),
            Cuota.saldo_pendiente > 0
        ).order_by(Cuota.numero.asc()).first()

        if primera_cuota_abierta:
            pagos_cuota_abierta = Pago.query.filter(
                Pago.cuota_id == primera_cuota_abierta.id,
                Pago.activo == True
            ).all()
            capital_abonado = sum((p.valor_aplicado_capital or 0) for p in pagos_cuota_abierta)
            saldo_real_credito = round(max((primera_cuota_abierta.saldo_inicial or 0) - capital_abonado, 0), 2)
        else:
            saldo_real_credito = 0


        # 1. Renderizar HTML del recibo PNG con las variables correctas
        html_recibo = render_template(
            'recibo_deuda_fecha.html', 
            credito=credito,
            pagos=pagos,
            filas=filas_recibo,
            total_pagado=total_pagado_calc,
            observacion=observacion_param
        )

        ruta_static_abs = os.path.abspath('static')
        html_final = html_recibo.replace('src="/static/', f'src="file:///{ruta_static_abs}/')
        html_final = html_final.replace('src="static/', f'src="file:///{ruta_static_abs}/')

        # 2. Generar imagen PNG
        os.makedirs('static', exist_ok=True)
        nombre_imagen = f"Recibo_DeudaFecha_{credito_id}_{datetime.now().strftime('%Y%m%d%H%M%S')}.png"
        ruta_imagen = os.path.join('static', nombre_imagen)

        hti = get_html2image_instance()
        if not hti:
            return {
                "exito": False,
                "mensaje": "Error del servidor: No se pudo iniciar el generador de imágenes."
            }

        hti.screenshot(
            html_str=html_final,
            save_as=nombre_imagen,
            size=(1050, 850)
        )

        if not os.path.exists(ruta_imagen):
            return {
                "exito": False,
                "mensaje": "No se pudo generar la imagen del recibo de deuda a la fecha."
            }

        # Objeto resumen puente para correo_cliente.html
        class ResumenPagoBatch:
            def __init__(self, valor_total):
                self.valor = valor_total

        pago_resumen_correo = ResumenPagoBatch(total_pagado_calc)

        # 3. Configurar API de Brevo
        configuration = Configuration()
        configuration.api_key['api-key'] = current_app.config.get('BREVO_API_KEY')
        api_instance = TransactionalEmailsApi(ApiClient(configuration))

        # 4. Construir y enviar correo
        msg = SendSmtpEmail(
            to=[{"email": correo_cliente, "name": nombre_cliente}],
            cc=[{"email": "carteraconstructoracrv@hotmail.com", "name": "Cartera_CRV"}],
            reply_to={"email": "carteraconstructoracrv@hotmail.com"},
            subject=f"Comprobante de Caja - Pago Deuda a la Fecha Crédito",
            html_content=render_template(
                'correo_cliente.html',
                nombre_cliente=nombre_cliente,
                credito=credito,
                pagos=pagos,
                pago=pago_resumen_correo,
                mora_aplicada=mora_total_calc,
                saldo_pendiente=saldo_real_credito
            ),
            sender={
                "name": "Financiera CRV", 
                "email": current_app.config.get('MAIL_DEFAULT_SENDER') or os.environ.get('MAIL_DEFAULT_SENDER')
            },
            attachment=[
                SendSmtpEmailAttachment(
                    content=base64.b64encode(open(ruta_imagen, 'rb').read()).decode('utf-8'),
                    name=nombre_imagen
                )
            ]
        )
        
        api_instance.send_transac_email(msg)
        return {
            "exito": True, 
            "mensaje": f"Comprobante de deuda a la fecha enviado exitosamente al correo {correo_cliente}."
        }

    except Exception as e:
        print(f"ERROR AL ENVIAR EL CORREO DE DEUDA FECHA: {str(e)}")
        traceback.print_exc()
        return {
            "exito": False, 
            "mensaje": f"No se pudo enviar el correo: {str(e)}"
        }
    finally:
        if ruta_imagen and os.path.exists(ruta_imagen):
            os.remove(ruta_imagen)


@app.route('/abono_capital/<int:credito_id>', methods=['GET', 'POST'])
def abono_capital(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)
    cuotas = Cuota.query.filter_by(credito_id=credito.id).order_by(Cuota.numero.asc()).all()
    
    # Identificar la cuota activa (primera no pagada) y extraer su saldo_inicial exacto
    cuota_referencia_saldo = next(
        (c for c in cuotas if c.estado != 'PAGADO' and round(c.saldo_pendiente or 0, 2) > 0),
        None
    )    
    saldo_actual_abono = cuota_referencia_saldo.saldo_inicial if cuota_referencia_saldo else 0

    actualizar_mora_credito(credito, date.today())
    db.session.commit()

    cuotas_credito = Cuota.query.filter_by(
        credito_id=credito.id
    ).order_by(Cuota.numero.asc()).all()


    abonos_capital = AbonoCapital.query.filter_by(
        credito_id=credito.id
    ).order_by(AbonoCapital.fecha.desc()).all()

    cuotas_activas = Cuota.query.filter(
        Cuota.credito_id == credito.id,
        Cuota.estado.in_(['PENDIENTE', 'EN MORA', 'ABONO'])
    ).order_by(Cuota.numero).all()

    hoy = date.today()
    cuotas_exigibles_hoy = [
        cuota for cuota in cuotas_activas
        if (cuota.fecha_pago.date() if isinstance(cuota.fecha_pago, datetime) else cuota.fecha_pago) <= hoy
    ]

    deuda_total_fecha = round(
        sum((cuota.saldo_pendiente or 0) + (cuota.interes_mora or 0) for cuota in cuotas_exigibles_hoy),
        2
    )

    if request.method == 'POST':
        fecha_pago = datetime.strptime(request.form['fecha_pago'], '%Y-%m-%d')
        fecha_pago_date = fecha_pago.date()

        valor_pago = limpiar_valor_moneda(request.form['valor'])
        medio_pago = request.form['medio_pago']

        if medio_pago == 'OTRO':
            medio_pago_otro = request.form.get('medio_pago_otro', '').strip()
            if not medio_pago_otro:
                return "Debes escribir el otro medio de pago"
            medio_pago = medio_pago_otro

        if valor_pago <= 0:
            return "El abono a capital debe ser mayor que cero"

        saldo_real_credito = round(sum(
            cuota.capital or 0
            for cuota in Cuota.query.filter(
                Cuota.credito_id == credito.id,
                Cuota.estado.in_(['PENDIENTE', 'EN MORA', 'ABONO'])
            ).all()
        ), 2)

        if credito.saldo_actual is None or credito.saldo_actual <= 0:
            credito.saldo_actual = saldo_real_credito
            db.session.flush()

        if valor_pago > credito.saldo_actual:
            from flask import flash

            flash("El abono a capital no puede ser mayor al saldo actual del crédito", "abono_error")
            return redirect(url_for('abono_capital', credito_id=credito.id))

        # Validar deuda según la fecha real del abono
        actualizar_mora_credito(credito, fecha_pago_date)
        db.session.flush()

        cuotas_en_fecha = Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.estado.in_(['PENDIENTE', 'EN MORA', 'ABONO'])
        ).order_by(Cuota.numero).all()

        cuotas_exigibles_fecha = [
            cuota for cuota in cuotas_en_fecha
            if (cuota.fecha_pago.date() if isinstance(cuota.fecha_pago, datetime) else cuota.fecha_pago) <= fecha_pago_date
        ]

        deuda_en_fecha_abono = round(
            sum((cuota.saldo_pendiente or 0) + (cuota.interes_mora or 0) for cuota in cuotas_exigibles_fecha),
            2
        )

        if deuda_en_fecha_abono > 0:
            db.session.rollback()
            return f"No se puede hacer abono a capital porque en la fecha seleccionada existía deuda exigible por {formato_cop(deuda_en_fecha_abono)}"

        credito.saldo_actual = round(credito.saldo_actual - valor_pago, 2)

        if credito.saldo_actual < 0:
            credito.saldo_actual = 0

        cuota_referencia = Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.fecha_pago >= fecha_pago_date
        ).order_by(Cuota.numero.asc()).first()

        if not cuota_referencia:
            cuota_referencia = Cuota.query.filter(
                Cuota.credito_id == credito.id,
                Cuota.estado.in_(['PENDIENTE', 'EN MORA', 'ABONO'])
            ).order_by(Cuota.numero.asc()).first()

        if not cuota_referencia:
            db.session.rollback()
            return "No se encontró una cuota pendiente para aplicar el abono a capital"

        cuota_referencia.saldo_inicial = round(credito.saldo_actual, 2)
        if hasattr(cuota_referencia, 'saldo_restante'):
            cuota_referencia.saldo_restante = round(credito.saldo_actual, 2)

        abono = AbonoCapital(
            credito_id=credito.id,
            fecha=fecha_pago,
            valor=valor_pago,
            #saldo_actual=saldo_actual_abono,
            medio_pago=medio_pago,
            observacion="ABONO A CAPITAL"
        )
        if hasattr(AbonoCapital, 'cuota_id'):
            abono.cuota_id = cuota_referencia.id
        db.session.add(abono)
        db.session.flush()

        fecha_ref = cuota_referencia.fecha_pago
        if isinstance(fecha_ref, datetime):
            fecha_ref = fecha_ref.date()

        fecha_base_calc = sumar_meses(fecha_ref, -1)

        if credito.tipo_cuota == 'VARIABLE' and credito.tipo_interes == 'VARIABLE':
            recalcular_cuotas_variables_pendientes(
                credito=credito,
                cuota_actual_numero=cuota_referencia.numero - 1,
                fecha_base=fecha_base_calc
            )
        else:
            recalcular_cuotas_pendientes(
                credito=credito,
                cuota_actual_numero=cuota_referencia.numero - 1,
                fecha_base=fecha_base_calc
            )

        actualizar_mora_credito(credito, date.today())

        db.session.commit()

        return redirect(url_for("ver_recibo_abono_capital", abono_id=abono.id))

    return render_template(
        'abono_capital.html',
        credito=credito,
        deuda_total_fecha=deuda_total_fecha,
        saldo_actual=saldo_actual_abono,
        abonos_capital=abonos_capital
    )

@app.route('/configuracion_tasa', methods=['GET', 'POST'])
def configuracion_tasa():
    if 'user' not in session:
        return redirect('/login')

    if request.method == 'POST':
        anio = int(request.form['anio'])
        mes = int(request.form['mes'])
        tasa_anual = float(str(request.form['tasa_anual']).replace(',', '.'))

        tasa_mensual = convertir_tasa_anual_a_mensual(tasa_anual)
        tasa_diaria = convertir_tasa_mensual_a_diaria(tasa_mensual)

        tasa_periodo = TasaPeriodo.query.filter_by(anio=anio, mes=mes).first()

        if not tasa_periodo:
            tasa_periodo = TasaPeriodo(
                anio=anio,
                mes=mes,
                tasa_anual=tasa_anual,
                tasa_mensual=tasa_mensual,
                tasa_diaria=tasa_diaria
            )
            db.session.add(tasa_periodo)
        else:
            tasa_periodo.tasa_anual = tasa_anual
            tasa_periodo.tasa_mensual = tasa_mensual
            tasa_periodo.tasa_diaria = tasa_diaria

        # respaldo global opcional
        configuracion = ConfiguracionTasa.query.first()
        if not configuracion:
            configuracion = ConfiguracionTasa(
                nombre='TASA_MORA',
                tasa_anual=tasa_anual,
                tasa_mensual=tasa_mensual,
                tasa_diaria=tasa_diaria
            )
            db.session.add(configuracion)
        else:
            configuracion.tasa_anual = tasa_anual
            configuracion.tasa_mensual = tasa_mensual
            configuracion.tasa_diaria = tasa_diaria

        db.session.commit()
        flash(f'Tasa guardada correctamente para {mes}/{anio}', 'success')
        return redirect(url_for('configuracion_tasa'))

    tasas = TasaPeriodo.query.order_by(TasaPeriodo.anio.desc(), TasaPeriodo.mes.asc()).all()

    return render_template(
        'configuracion_tasa.html',
        tasas=tasas
    )


@app.route('/liquidar_credito/<int:credito_id>', methods=['GET', 'POST'])
def liquidar_credito(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)

    cuotas_activas = Cuota.query.filter(
        Cuota.credito_id == credito.id,
        Cuota.estado.in_(['PENDIENTE', 'EN MORA', 'ABONO'])
    ).order_by(Cuota.numero).all()

    if not cuotas_activas:
        return "Este crédito ya se encuentra liquidado"

    if request.method == 'POST':
        fecha_pago = datetime.strptime(request.form['fecha_pago'], '%Y-%m-%d').date()
        valor_pago = limpiar_valor_moneda(request.form['valor'])
        medio_pago = request.form['medio_pago']
        observacion = request.form.get('observacion','').strip()
        numero_referencia= request.form.get('numero_referencia', '').strip()
        
        pago_duplicado = Pago.query.filter_by(numero_referencia=numero_referencia).first()
        if pago_duplicado:
            return f"Error: El número de referencia '{numero_referencia}' ya se encuentra registrado en otro pago. Por favor verifique el comprobante."
        

        if medio_pago == 'OTRO':
            medio_pago_otro = request.form.get('medio_pago_otro', '').strip()
            if not medio_pago_otro:
                return "Debes escribir el otro medio de pago"
            medio_pago = medio_pago_otro

        if valor_pago <= 0:
            return "El valor de la liquidación debe ser mayor que cero"

        actualizar_mora_credito(credito, fecha_pago)
        db.session.commit()

        cuotas_activas = Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.estado.in_(['PENDIENTE', 'EN MORA', 'ABONO'])
        ).order_by(Cuota.numero).all()

        if not cuotas_activas:
            return "Este crédito ya se encuentra liquidado"

        # Calcular componentes de liquidación
        componentes = calcular_componentes_liquidacion(credito, fecha_pago)

        cuota_actual = componentes['cuota_actual']
        capital_insoluto = componentes['capital_insoluto']
        interes_corriente = componentes['interes_corriente']
        total_mora = componentes['total_mora']
        total_liquidacion = componentes['total_liquidacion']

        if round(valor_pago) != round(total_liquidacion):
            return (
                f"El valor ingresado no coincide con la liquidación exacta. "
                f"Debes pagar {round(total_liquidacion)}"
            )

        pago = Pago(
            cuota_id=cuota_actual.id,
            fecha=fecha_pago,
            valor=valor_pago,
            medio_pago=medio_pago,
            observacion= observacion if observacion else "Liquidacion total del crédito",
            valor_aplicado_mora=round(total_mora, 2),
            valor_aplicado_interes=round(interes_corriente, 2),
            valor_aplicado_capital=round(capital_insoluto, 2),
            valor_aplicado_prepago_capital=0,
            tipo_pago='LIQUIDACION_TOTAL',
            dias_mora_pagados=cuota_actual.dias_mora or 0,
            mora_generada_al_pago=total_mora,
            saldo_pendiente_antes_pago=capital_insoluto,
            total_exigible_al_pago=total_liquidacion,
            numero_referencia=numero_referencia
        )
        db.session.add(pago)

        for cuota in cuotas_activas:
            cuota.saldo_pendiente = 0
            cuota.dias_mora = 0
            cuota.interes_mora = 0
            cuota.total_cobro = 0
            cuota.estado = 'LIQUIDADA'

        credito.saldo_actual = 0
        credito.cuota_mensual = 0

        if hasattr(credito, 'fecha_liquidacion'):
            credito.fecha_liquidacion = fecha_pago
        if hasattr(credito, 'valor_liquidado'):
            credito.valor_liquidado = valor_pago

        db.session.commit()

        resultado_correo = enviar_recibo_liquidar_por_correo(pago.id)
        flash(resultado_correo, 'estado_correo')

        db.session.refresh(credito)
        cuotas_pendientes = Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.estado.in_(['PENDIENTE', 'EN MORA', 'ABONO'])
        ).count()

        total_cuotas = Cuota.query.filter_by(credito_id=credito.id).count()
        cuotas_cerradas = Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.estado.in_(['LIQUIDADA', 'CANCELADO', 'PAGADA'])
        ).count()

        saldo_en_cero = float(getattr(credito, 'saldo_actual', 0) or 0) <= 0

        if saldo_en_cero and cuotas_pendientes == 0 and total_cuotas > 0 and cuotas_cerradas == total_cuotas:
            resultado_paz = enviar_paz_y_salvo_por_correo(credito.id)
            flash(resultado_paz, 'estado_paz_y_salvo')

        return redirect(url_for('ver_recibo_pago', pago_id=pago.id))

    # --- MODO GET --- Lee la fecha seleccionada en la URL (si existe) o usa hoy por defecto
    fecha_param = request.args.get('fecha_pago')
    if fecha_param:
        fecha_evaluar = datetime.strptime(fecha_param, '%Y-%m-%d').date()
    else:
        fecha_evaluar = datetime.utcnow().date()

    actualizar_mora_credito(credito, fecha_evaluar)
    db.session.commit()

    cuotas_activas = Cuota.query.filter(
        Cuota.credito_id == credito.id,
        Cuota.estado.in_(['PENDIENTE', 'EN MORA', 'ABONO'])
    ).order_by(Cuota.numero).all()

    if not cuotas_activas:
        return "Este crédito ya se encuentra liquidado"

    componentes = calcular_componentes_liquidacion(credito, fecha_evaluar)

    cuota_actual = componentes['cuota_actual']
    capital_insoluto = componentes['capital_insoluto']
    interes_corriente = componentes['interes_corriente']
    total_mora = componentes['total_mora']
    total_liquidacion = componentes['total_liquidacion']

    return render_template(
        'liquidar_credito.html',
        credito=credito,
        cuota_actual=cuota_actual,
        capital_insoluto=capital_insoluto,
        interes_corriente=interes_corriente,
        total_mora=total_mora,
        total_liquidacion=total_liquidacion,
        fecha_seleccionada=fecha_evaluar.strftime('%Y-%m-%d')
    )


def enviar_recibo_liquidar_por_correo(pago_id):
    ruta_imagen = None
    try:
        pago = Pago.query.get_or_404(pago_id)
        db.session.refresh(pago)
        
        # Obtener cuota y crédito asociado
        cuota_asociada = Cuota.query.get(pago.cuota_id) if pago.cuota_id else None
        credito = Credito.query.get(cuota_asociada.credito_id) if cuota_asociada else None
        
        if not credito:
            return {
                "exito": False, 
                "mensaje": "No se encontró el crédito asociado al pago de liquidación."
            }
        db.session.refresh(credito)

        correo_cliente = getattr(credito, 'correo_cliente', None)
        if not correo_cliente or correo_cliente == 'No registrado':
            return {
                "exito": False, 
                "mensaje": "El cliente no cuenta con un correo electrónico registrado."
            }

        nombre_cliente = getattr(credito, 'cliente', 'Cliente')

        # 1. Renderizar HTML del recibo PNG de liquidación (pasando 'cuota')
        html_recibo = render_template(
            'recibo_pago.html', 
            pago=pago,
            credito=credito,
            cuota=cuota_asociada
        )

        ruta_static_abs = os.path.abspath('static')
        html_final = html_recibo.replace('src="/static/', f'src="file:///{ruta_static_abs}/')
        html_final = html_final.replace('src="static/', f'src="file:///{ruta_static_abs}/')

        # 2. Generar imagen PNG
        os.makedirs('static', exist_ok=True)
        nombre_imagen = f"Recibo_Liquidar_{pago_id}_{datetime.now().strftime('%Y%m%d%H%M%S')}.png"
        ruta_imagen = os.path.join('static', nombre_imagen)

        hti = get_html2image_instance()
        if not hti:
            return {
                "exito": False,
                "mensaje": "Error del servidor: No se pudo iniciar el generador de imágenes."
            }

        hti.screenshot(
            html_str=html_final,
            save_as=nombre_imagen,
            size=(1050, 900)
        )

        if not os.path.exists(ruta_imagen):
            return {
                "exito": False,
                "mensaje": "No se pudo generar la imagen del recibo de liquidación."
            }

        # 3. Configurar API de Brevo
        configuration = Configuration()
        configuration.api_key['api-key'] = current_app.config.get('BREVO_API_KEY')
        api_instance = TransactionalEmailsApi(ApiClient(configuration))

        # 4. Construir y enviar correo
        msg = SendSmtpEmail(
            to=[{"email": correo_cliente, "name": nombre_cliente}],
            cc=[{"email": "carteraconstructoracrv@hotmail.com", "name": "Cartera_CRV"}],
            reply_to={"email": "carteraconstructoracrv@hotmail.com"},
            subject=f"Comprobante de Liquidación Total - Crédito N° {credito.numero_pagare or credito.id}",
            html_content=render_template(
                'correo_cliente.html',
                nombre_cliente=nombre_cliente,
                credito=credito,
                pago=pago,
                mora_aplicada=pago.valor_aplicado_mora or 0,
                saldo_pendiente=0
            ),
            sender={
                "name": "Financiera CRV", 
                "email": current_app.config.get('MAIL_DEFAULT_SENDER') or os.environ.get('MAIL_DEFAULT_SENDER')
            },
            attachment=[
                SendSmtpEmailAttachment(
                    content=base64.b64encode(open(ruta_imagen, 'rb').read()).decode('utf-8'),
                    name=nombre_imagen
                )
            ]
        )
        
        api_instance.send_transac_email(msg)
        return {
            "exito": True, 
            "mensaje": f"Comprobante de liquidación total enviado exitosamente al correo {correo_cliente}."
        }

    except Exception as e:
        print(f"ERROR AL ENVIAR EL CORREO DE LIQUIDACION: {str(e)}")
        traceback.print_exc()
        return {
            "exito": False, 
            "mensaje": f"No se pudo enviar el correo de liquidación: {str(e)}"
        }
    finally:
        if ruta_imagen and os.path.exists(ruta_imagen):
            os.remove(ruta_imagen)

from datetime import datetime, date, timedelta
from collections import defaultdict
import calendar
from sqlalchemy.orm import joinedload

def construir_datos_reporte(anio_seleccionado, sede_seleccionada, mes_seleccionado=None):
    def fecha_solo_fecha(valor):
        if valor is None:
            return None
        if isinstance(valor, datetime):
            return valor.date()
        return valor

    def sede_normalizada(sede):
        if not sede:
            return 'CRV'
        sede = str(sede).strip().upper()
        if sede == 'SAS':
            return 'CRV'
        return sede

    # Normalizar filtros
    filtro_anio = None
    if anio_seleccionado and str(anio_seleccionado).upper() != "TODOS":
        try:
            filtro_anio = int(anio_seleccionado)
        except (ValueError, TypeError):
            filtro_anio = None

    filtro_mes = None
    if mes_seleccionado and str(mes_seleccionado).upper() != "TODOS":
        try:
            val_mes = str(mes_seleccionado).strip().upper()
            meses_map = {
                'ENERO': 1, 'FEBRERO': 2, 'MARZO': 3, 'ABRIL': 4,
                'MAYO': 5, 'JUNIO': 6, 'JULIO': 7, 'AGOSTO': 8,
                'SEPTIEMBRE': 9, 'OCTUBRE': 10, 'NOVIEMBRE': 11, 'DICIEMBRE': 12
            }
            filtro_mes = int(val_mes) if val_mes.isdigit() else meses_map.get(val_mes, None)
        except (ValueError, TypeError):
            filtro_mes = None

    # Sedes disponibles
    sedes_db = db.session.query(Credito.sede).distinct().all()
    sedes_base = sorted(list(set([sede_normalizada(s[0]) for s in sedes_db if s[0]])))
    if not sedes_base:
        sedes_base = ['CRV']

    if sede_seleccionada == 'TODAS':
        sedes_filtradas = sedes_base
    else:
        sedes_filtradas = [sede_seleccionada]

    def credito_aplica(credito):
        return sede_normalizada(credito.sede) in sedes_filtradas

    creditos = Credito.query.all()
    creditos_filtrados = [c for c in creditos if credito_aplica(c)]
    ids_creditos_filtrados = [c.id for c in creditos_filtrados]
    creditos_map = {c.id: c for c in creditos_filtrados}

    # =========================================================================
    # PRECARGA MASIVA EN MEMORIA
    # =========================================================================

    # 1. Precargar inyecciones
    inyecciones_query = db.session.query(
        InyeccionCapital.credito_id,
        db.extract('year', InyeccionCapital.fecha).label('anio'),
        db.extract('month', InyeccionCapital.fecha).label('mes'),
        db.func.sum(InyeccionCapital.valor)
    )
    if ids_creditos_filtrados:
        inyecciones_query = inyecciones_query.filter(InyeccionCapital.credito_id.in_(ids_creditos_filtrados))
    
    inyecciones_rows = inyecciones_query.group_by(
        InyeccionCapital.credito_id, 
        db.extract('year', InyeccionCapital.fecha),
        db.extract('month', InyeccionCapital.fecha)
    ).all()

    inyecciones_map = defaultdict(float)
    inyecciones_map_global = defaultdict(float)
    for cid, anio_i, mes_i, val in inyecciones_rows:
        v = float(val or 0)
        inyecciones_map_global[cid] += v
        if anio_i and mes_i:
            inyecciones_map[(cid, int(anio_i), int(mes_i))] += v
        if anio_i:
            inyecciones_map[(cid, int(anio_i), None)] += v

    def total_inyecciones_credito(credito_id, anio=None, mes=None):
        a_int = int(anio) if anio and str(anio).upper() != "TODOS" else None
        m_int = int(mes) if mes and str(mes).upper() != "TODOS" else None
        if a_int and m_int:
            return round(inyecciones_map.get((credito_id, a_int, m_int), 0.0), 2)
        elif a_int:
            return round(inyecciones_map.get((credito_id, a_int, None), 0.0), 2)
        return round(inyecciones_map_global.get(credito_id, 0.0), 2)

    # 2. Precargar abonos
    abonos_query = db.session.query(
        AbonoCapital.credito_id,
        db.extract('year', AbonoCapital.fecha).label('anio'),
        db.extract('month', AbonoCapital.fecha).label('mes'),
        db.func.sum(AbonoCapital.valor)
    ).filter(AbonoCapital.activo == True)

    if hasattr(AbonoCapital, 'reversado'):
        abonos_query = abonos_query.filter(AbonoCapital.reversado == False)
    if ids_creditos_filtrados:
        abonos_query = abonos_query.filter(AbonoCapital.credito_id.in_(ids_creditos_filtrados))

    abonos_rows = abonos_query.group_by(
        AbonoCapital.credito_id,
        db.extract('year', AbonoCapital.fecha),
        db.extract('month', AbonoCapital.fecha)
    ).all()

    abonos_map = defaultdict(float)
    abonos_map_global = defaultdict(float)
    for cid, anio_a, mes_a, val in abonos_rows:
        v = float(val or 0)
        abonos_map_global[cid] += v
        if anio_a and mes_a:
            abonos_map[(cid, int(anio_a), int(mes_a))] += v
        if anio_a:
            abonos_map[(cid, int(anio_a), None)] += v

    def total_abonos_credito(credito_id, anio=None, mes=None):
        a_int = int(anio) if anio and str(anio).upper() != "TODOS" else None
        m_int = int(mes) if mes and str(mes).upper() != "TODOS" else None
        if a_int and m_int:
            return round(abonos_map.get((credito_id, a_int, m_int), 0.0), 2)
        elif a_int:
            return round(abonos_map.get((credito_id, a_int, None), 0.0), 2)
        return round(abonos_map_global.get(credito_id, 0.0), 2)

    # 3. Precargar cuotas por crédito
    cuotas_por_credito_dict = defaultdict(list)
    if ids_creditos_filtrados:
        todas_cuotas = Cuota.query.filter(Cuota.credito_id.in_(ids_creditos_filtrados)).all()
        for q in todas_cuotas:
            cuotas_por_credito_dict[q.credito_id].append(q)

    # 4. Precargar fechas de pagos por cuota
    pagos_fecha_map = {}
    if ids_creditos_filtrados:
        pagos_fechas_query = db.session.query(
            Pago.cuota_id,
            db.func.max(Pago.fecha)
        ).join(Cuota, Pago.cuota_id == Cuota.id)\
         .filter(Pago.activo == True, Cuota.credito_id.in_(ids_creditos_filtrados))
        
        if hasattr(Pago, 'reversado'):
            pagos_fechas_query = pagos_fechas_query.filter(Pago.reversado == False)
            
        for q_id, f_max in pagos_fechas_query.group_by(Pago.cuota_id).all():
            pagos_fecha_map[q_id] = fecha_solo_fecha(f_max)

    # 5. Precargar total pagado acumulado por cuota
    pagos_por_cuota = defaultdict(float)
    if ids_creditos_filtrados:
        pagos_cuotas_query = db.session.query(
            Pago.cuota_id,
            db.func.sum(Pago.valor)
        ).join(Cuota, Pago.cuota_id == Cuota.id)\
         .filter(Pago.activo == True, Cuota.credito_id.in_(ids_creditos_filtrados))
        
        if hasattr(Pago, 'reversado'):
            pagos_cuotas_query = pagos_cuotas_query.filter(Pago.reversado == False)
            
        for q_id, total_pago in pagos_cuotas_query.group_by(Pago.cuota_id).all():
            pagos_por_cuota[q_id] = float(total_pago or 0)

    def calcular_capital_recaudado_individual_opt(credito_id, lista_cuotas):
        total_cap_pagado = 0.0
        for c in lista_cuotas:
            pagos_cuota = pagos_por_cuota.get(c.id, 0.0)
            if pagos_cuota > 0:
                interes_cuota = float(getattr(c, 'interes', 0) or 0)
                cap_cuota = float(getattr(c, 'capital', 0) or 0)
                excedente_para_capital = max(0.0, pagos_cuota - interes_cuota)
                cap_efectivo_cuota = min(cap_cuota, excedente_para_capital)
                total_cap_pagado += cap_efectivo_cuota
        return total_cap_pagado

    # =========================================================================
    # RANGO DE FECHAS PARA EVALUACIÓN DEL PERIODO
    # =========================================================================
    hoy = date.today()
    if filtro_anio and filtro_mes:
        inicio_periodo = date(filtro_anio, filtro_mes, 1)
        if filtro_mes == 12:
            fin_periodo = date(filtro_anio + 1, 1, 1)
        else:
            fin_periodo = date(filtro_anio, filtro_mes + 1, 1)
    elif filtro_anio:
        inicio_periodo = date(filtro_anio, 1, 1)
        fin_periodo = date(filtro_anio + 1, 1, 1)
    else:
        inicio_periodo = date(2000, 1, 1)
        fin_periodo = hoy + timedelta(days=1)

    # ===============================
    # RECAUDO Y CAUSACIÓN DE INTERÉS
    # ===============================  
    ids_reest_creditos = {c.id for c in creditos_filtrados if str(getattr(c, 'estado', '')).strip().upper() == 'REESTRUCTURADO'}
    ids_reest_cuotas = set()
    if ids_creditos_filtrados:
        ids_reest_cuotas = {
            row[0] for row in db.session.query(Cuota.credito_id)
            .join(Credito, Cuota.credito_id == Credito.id)
            .filter(
                db.func.upper(Cuota.estado) == 'REESTRUCTURADO',
                Credito.id.in_(ids_creditos_filtrados)
            ).distinct().all()
        }
    ids_reest_set = ids_reest_creditos.union(ids_reest_cuotas)
    ids_operativos = [cid for cid in ids_creditos_filtrados if cid not in ids_reest_set]

    # Pagos del periodo con carga ansiosa para evitar consultas repetidas N+1
    pagos_query = db.session.query(Pago)\
        .options(joinedload(Pago.cuota).joinedload(Cuota.credito))\
        .join(Cuota, Pago.cuota_id == Cuota.id)\
        .filter(
            Pago.activo == True,
            Cuota.credito_id.in_(ids_operativos) if ids_operativos else False
        )
    if hasattr(Pago, 'reversado'):
        pagos_query = pagos_query.filter(Pago.reversado == False)
    if filtro_anio is not None:
        pagos_query = pagos_query.filter(db.extract('year', Pago.fecha) == filtro_anio)
    if filtro_mes is not None:
        pagos_query = pagos_query.filter(db.extract('month', Pago.fecha) == filtro_mes)
    pagos_anio = pagos_query.distinct(Pago.id).all()

    # Mapeo previo de pagos por cuota (Resuelve el error de UnboundLocalError)
    pago_por_cuota_id_map = {}
    for p in pagos_anio:
        if getattr(p, 'cuota_id', None) is not None:
            cid_str = str(p.cuota_id)
            if cid_str not in pago_por_cuota_id_map:
                pago_por_cuota_id_map[cid_str] = p

    # Cuotas del periodo
    cuotas_query = db.session.query(Cuota, Credito)\
        .join(Credito, Cuota.credito_id == Credito.id)\
        .filter(Credito.id.in_(ids_operativos) if ids_operativos else False)
    if filtro_anio is not None:
        cuotas_query = cuotas_query.filter(db.extract('year', Cuota.fecha_pago) == filtro_anio)
    if filtro_mes is not None:
        cuotas_query = cuotas_query.filter(db.extract('month', Cuota.fecha_pago) == filtro_mes)
    cuotas_anio = cuotas_query.all()
    

    # Totales prestado
    query_prestado = db.session.query(
        db.func.coalesce(db.func.sum(Credito.monto_financiado), 0)
    ).filter(Credito.id.in_(ids_operativos))
    if filtro_anio:
        query_prestado = query_prestado.filter(db.extract('year', Credito.fecha_creacion) == filtro_anio)
    if filtro_mes and filtro_anio:
        query_prestado = query_prestado.filter(db.extract('month', Credito.fecha_creacion) == filtro_mes)

    total_prestado_creditos = query_prestado.scalar() or 0
    total_inyecciones = sum(total_inyecciones_credito(cid, anio_seleccionado, mes_seleccionado) for cid in ids_operativos)
    total_prestado = round(float(total_prestado_creditos) + float(total_inyecciones), 2)

    def capital_recaudado_global_filtrado(lista_ids, anio=None, mes=None):
        if not lista_ids:
            return 0
        es_historico = not filtro_anio and not filtro_mes
        if es_historico:
            valor_cuotas_cap = db.session.query(
                db.func.coalesce(db.func.sum(Cuota.capital), 0)
            ).filter(
                Cuota.credito_id.in_(lista_ids),
                Cuota.estado.in_(['PAGADA', 'LIQUIDADA'])
            ).scalar() or 0
            abonos = sum(abonos_map_global[cid] for cid in lista_ids)
            return round(valor_cuotas_cap + abonos, 2)
        else:
            query_pagos_cap = db.session.query(
                db.func.coalesce(db.func.sum(Cuota.capital), 0)
            ).join(Pago, Pago.cuota_id == Cuota.id).filter(
                Cuota.credito_id.in_(lista_ids),
                Pago.activo == True
            )
            if hasattr(Pago, 'reversado'):
                query_pagos_cap = query_pagos_cap.filter(Pago.reversado == False)
            if filtro_anio:
                query_pagos_cap = query_pagos_cap.filter(db.extract('year', Pago.fecha) == filtro_anio)
            if filtro_mes:
                query_pagos_cap = query_pagos_cap.filter(db.extract('month', Pago.fecha) == filtro_mes)

            total_abonos_periodo = sum(total_abonos_credito(cid, anio, mes) for cid in lista_ids)
            return round((query_pagos_cap.scalar() or 0) + total_abonos_periodo, 2)

    total_recaudado = capital_recaudado_global_filtrado(ids_operativos, anio_seleccionado, mes_seleccionado)

    saldo_actual_total = round(
        db.session.query(db.func.coalesce(db.func.sum(Credito.saldo_actual), 0))
        .filter(Credito.id.in_(ids_operativos)).scalar() if ids_operativos else 0,
        2
    )

    interes_corriente_causado = round(
        sum(q[0].interes or 0 for q in cuotas_anio if getattr(q[0], 'credito_id', None) not in ids_reest_set), 
        2
    )

    # -------------------------------------------------------------------------
    # PRECARGA DE MORA POR CUOTA (sin filtrar por fecha de pago)
    # La mora causada pertenece al mes de VENCIMIENTO de la cuota, sin importar
    # cuándo se pagó. Por eso se consultan TODOS los pagos de la cuota.
    # -------------------------------------------------------------------------
    mora_generada_pago_map = defaultdict(float)   # mayor mora generada al momento del pago, por cuota
    mora_aplicada_cuota_map = defaultdict(float)  # total de mora efectivamente cobrada, por cuota
    if ids_creditos_filtrados:
        mora_pagos_query = db.session.query(
            Pago.cuota_id,
            db.func.max(Pago.mora_generada_al_pago),
            db.func.sum(Pago.valor_aplicado_mora)
        ).join(Cuota, Pago.cuota_id == Cuota.id)\
         .filter(Pago.activo == True, Cuota.credito_id.in_(ids_creditos_filtrados))

        if hasattr(Pago, 'reversado'):
            mora_pagos_query = mora_pagos_query.filter(Pago.reversado == False)

        for q_id, mora_gen_max, mora_aplic in mora_pagos_query.group_by(Pago.cuota_id).all():
            mora_generada_pago_map[q_id] = float(mora_gen_max or 0)
            mora_aplicada_cuota_map[q_id] = float(mora_aplic or 0)

    # =========================================================================
    # MORA CAUSADA DIARIA, REPARTIDA POR MES (principio de causación)
    #   - La mora corre día a día desde el día siguiente al vencimiento de la cuota
    #     hasta que se paga (o hasta hoy si sigue sin pagar).
    #   - Cada mes recibe SOLO los días de mora que ocurrieron dentro de ese mes.
    #   - Pagar tarde no mueve la mora de meses anteriores: queda en el mes que se causó.
    #   - Valor diario = mora total de la cuota / días totales de mora.
    # =========================================================================
    def distribuir_mora_cuota_por_mes(q):
        venc = fecha_solo_fecha(getattr(q, 'fecha_pago', None) or getattr(q, 'fecha_vencimiento', None))
        if not venc:
            return []

        # Mora total de la cuota: nunca se pierde por haberse pagado
        mora_total = max(
            mora_generada_pago_map.get(q.id, 0.0),
            mora_aplicada_cuota_map.get(q.id, 0.0),
            float(getattr(q, 'interes_mora', 0) or 0)
        )
        if mora_total <= 0:
            return []

        # Fecha en que termina de correr la mora: fecha del pago si la cuota está pagada, si no hoy
        estado_q = str(getattr(q, 'estado', '')).strip().upper()
        fecha_pago_q = pagos_fecha_map.get(q.id)
        if estado_q in ('PAGADA', 'LIQUIDADA') and fecha_pago_q:
            fin_mora = fecha_pago_q
        else:
            fin_mora = hoy

        dias_total = (fin_mora - venc).days
        if dias_total <= 0:
            # Sin días medibles: se deja en el mes de vencimiento para no perder el valor
            return [(venc.year, venc.month, mora_total)]

        valor_dia = mora_total / dias_total
        inicio_mora = venc + timedelta(days=1)

        resultado = []
        y, m = inicio_mora.year, inicio_mora.month
        while date(y, m, 1) <= fin_mora:
            ultimo_dia = calendar.monthrange(y, m)[1]
            desde = max(inicio_mora, date(y, m, 1))
            hasta = min(fin_mora, date(y, m, ultimo_dia))
            dias_mes = (hasta - desde).days + 1
            if dias_mes > 0:
                resultado.append((y, m, valor_dia * dias_mes))
            m += 1
            if m > 12:
                m = 1
                y += 1
        return resultado

    # Mapa (sede, año, mes) -> mora causada en ese mes. Se calcula una sola vez.
    mora_causada_mensual_map = defaultdict(float)
    for cid in ids_operativos:
        if cid in ids_reest_set:
            continue
        credito_obj = creditos_map.get(cid)
        if not credito_obj:
            continue
        sede_c = sede_normalizada(getattr(credito_obj, 'sede', None))
        for q in cuotas_por_credito_dict.get(cid, []):
            for a_m, m_m, v_m in distribuir_mora_cuota_por_mes(q):
                mora_causada_mensual_map[(sede_c, a_m, m_m)] += v_m

    def mora_causada_en_periodo(sede=None, anio=None, mes=None):
        total = 0.0
        for (s_k, a_k, m_k), v_k in mora_causada_mensual_map.items():
            if sede is not None and s_k != sede:
                continue
            if anio is not None and a_k != anio:
                continue
            if mes is not None and m_k != mes:
                continue
            total += v_k
        return round(total, 2)

    # =========================================================================
    # CÁLCULO DE MORA GENERAL
    # =========================================================================
    mora_causada_total = mora_causada_en_periodo(None, filtro_anio, filtro_mes if filtro_anio else None)
    mora_causada = round(mora_causada_total, 2)

    # Recaudo en el periodo
    interes_corriente_recaudado = round(
        sum(p.valor_aplicado_interes or 0 for p in pagos_anio if getattr(p, 'cuota', None) and p.cuota.credito_id not in ids_reest_set), 
        2
    )
    mora_recaudada = round(
        sum(p.valor_aplicado_mora or 0 for p in pagos_anio if getattr(p, 'cuota', None) and p.cuota.credito_id not in ids_reest_set), 
        2
    )

    diferencia_interes_corriente = round(interes_corriente_causado - interes_corriente_recaudado, 2)
    diferencia_mora = round(mora_causada - mora_recaudada, 2)
    diferencia_total = round(diferencia_interes_corriente + diferencia_mora, 2)

    capital_reestructurados = round(
        db.session.query(db.func.coalesce(db.func.sum(Credito.saldo_actual), 0))
        .filter(Credito.id.in_(list(ids_reest_set))).scalar() if ids_reest_set else 0,
        2
    )

    resumen_general = {
        'total_prestado': total_prestado,
        'total_recaudado': total_recaudado,
        'saldo_actual_total': saldo_actual_total,
        'interes_corriente_causado': interes_corriente_causado,
        'interes_corriente_recaudado': interes_corriente_recaudado,
        'mora_causada': mora_causada,
        'mora_recaudada': mora_recaudada,
        'diferencia_interes_corriente': diferencia_interes_corriente,
        'diferencia_mora': diferencia_mora,
        'diferencia_total': diferencia_total,
        'capital_reestructurados': capital_reestructurados
    }

    # =========================================================================
    # 1. FUNCIÓN DE RECAUDO DE CAPITAL Y FILTRADO POR FECHA DE CORTE
    # =========================================================================
    def get_recaudo_capital(p):
        if getattr(p, 'valor_aplicado_capital', None) is not None:
            return float(p.valor_aplicado_capital or 0)
        valor_total = float(getattr(p, 'valor', 0) or 0)
        int_app = float(getattr(p, 'valor_aplicado_interes', 0) or 0)
        mora_app = float(getattr(p, 'valor_aplicado_mora', 0) or 0)
        return max(0.0, valor_total - int_app - mora_app)

    # 1.1 CORTE ESTRICTO DE FECHA: Pagos realizados ÚNICAMENTE hasta fin_periodo
    pagos_corte_periodo = []
    for p in pagos_anio:
        f_pago = fecha_solo_fecha(getattr(p, 'fecha', None))
        if f_pago and f_pago <= fin_periodo:
            pagos_corte_periodo.append(p)

    # Mapa de pagos a cuotas vigentes al corte del periodo
    pagos_cuota_corte_map = defaultdict(list)
    for p in pagos_corte_periodo:
        cid = getattr(p, 'cuota_id', None)
        if cid:
            pagos_cuota_corte_map[cid].append(p)

    # =========================================================================
    # 3. AGRUPAMIENTO Y MAPPING DE DATOS
    # =========================================================================
    tiene_mes_especifico = mes_seleccionado is not None and str(mes_seleccionado).upper() != "TODOS"
    mes_sel_int = int(mes_seleccionado) if tiene_mes_especifico else None
    tiene_anio_especifico = anio_seleccionado is not None and str(anio_seleccionado).upper() != "TODOS"
    anio_sel_int = int(anio_seleccionado) if tiene_anio_especifico else None

    # Filtrar solo créditos operativos (excluyendo reestructurados)
    creditos_operativos_por_sede = defaultdict(list)
    for cid in set(ids_operativos):
        credito_obj = creditos_map.get(cid)
        if credito_obj and str(getattr(credito_obj, 'estado', 'ACTIVO')).strip().upper() not in ['REESTRUCTURADO', 'CANCELADA', 'LIQUIDADA']:
            s_norm = sede_normalizada(getattr(credito_obj, 'sede', 'OTRO'))
            creditos_operativos_por_sede[s_norm].append(credito_obj)

    pagos_por_sede_map = defaultdict(list)
    for p in pagos_corte_periodo:
        f_p = fecha_solo_fecha(getattr(p, 'fecha', None))
        if f_p and f_p.year == anio_sel_int:
            if not tiene_mes_especifico or f_p.month == mes_sel_int:
                credito_pago = None
                if getattr(p, 'cuota', None) and getattr(p.cuota, 'credito', None):
                    credito_pago = p.cuota.credito
                elif getattr(p, 'credito', None):
                    credito_pago = p.credito

                sede_pago = sede_normalizada(credito_pago.sede) if credito_pago and getattr(credito_pago, 'sede', None) else 'OTRO'
                pagos_por_sede_map[sede_pago].append(p)

    cuotas_mes_por_sede_map = defaultdict(list)
    for q, c in cuotas_anio:
        if str(getattr(c, 'estado', 'ACTIVO')).strip().upper() not in ['REESTRUCTURADO', 'CANCELADA', 'LIQUIDADA']:
            f_q = fecha_solo_fecha(getattr(q, 'fecha_pago', None) or getattr(q, 'fecha_vencimiento', None))
            if f_q and f_q.year == anio_sel_int:
                if not tiene_mes_especifico or f_q.month == mes_sel_int:
                    cuotas_mes_por_sede_map[sede_normalizada(c.sede)].append((q, c))

    creditos_por_sede_map = defaultdict(list)
    creditos_mes_por_sede_map = defaultdict(list)
    for c in creditos_filtrados:
        if str(getattr(c, 'estado', 'ACTIVO')).strip().upper() != 'REESTRUCTURADO':
            s_norm = sede_normalizada(c.sede)
            creditos_por_sede_map[s_norm].append(c)

            f_c = fecha_solo_fecha(getattr(c, 'fecha_inicio', None) or getattr(c, 'fecha_creacion', None) or getattr(c, 'fecha', None))
            if f_c and f_c.year == anio_sel_int:
                if not tiene_mes_especifico or f_c.month == mes_sel_int:
                    creditos_mes_por_sede_map[s_norm].append(c)

    # =========================================================================
    # 4. CONSTRUCCIÓN DEL RESUMEN POR SEDE
    # =========================================================================
    resumen_por_sede = []
    set_operativos = set(ids_operativos)

    # 1. Normalización de filtros
    es_anio_todos = str(anio_seleccionado).upper() in ['TODOS', 'NONE', '']
    es_mes_todos = str(mes_seleccionado).upper() in ['TODOS', 'NONE', '']

    anio_param = None if es_anio_todos else anio_seleccionado
    mes_param = None if es_mes_todos else mes_seleccionado

    try:
        filtro_anio = None if es_anio_todos else int(anio_seleccionado)
    except (ValueError, TypeError):
        filtro_anio = None

    try:
        filtro_mes = None if es_mes_todos else int(mes_seleccionado)
    except (ValueError, TypeError):
        filtro_mes = None

    def normalizar_sede_tabla(sede_raw):
        return str(sede_raw or '').upper().strip()

    # Referencias seguras a listas universales de Tablas Detalladas
    list_cuotas_anio = locals().get('cuotas_anio') or globals().get('cuotas_anio') or []
    list_pagos_anio = locals().get('pagos_anio') or globals().get('pagos_anio') or []
    map_mora_causada = locals().get('mora_causada_mensual_map') or globals().get('mora_causada_mensual_map') or {}

    for sede in sedes_filtradas:
        s_norm = normalizar_sede_tabla(sede)

        # 2. Créditos de la sede y filtrado operativo general
        creditos_sede = creditos_por_sede_map.get(sede, [])
        creditos_sede_validos = [c for c in creditos_sede if getattr(c, 'id', None) in set_operativos]
        ids_operativos_sede = [c.id for c in creditos_sede_validos]

        # 3. Asignación correcta de créditos del período para TOTAL PRESTADO
        # Si AMBOS filtros son TODOS-TODOS -> toma el histórico global de la sede
        if es_anio_todos and es_mes_todos:
            creditos_sede_mes = creditos_sede
        else:
            # Si hay un año o mes específico (ej: 2026) -> toma el mapa prefiltrado
            creditos_sede_mes = creditos_mes_por_sede_map.get(sede, [])
            if not creditos_sede_mes and es_anio_todos:
                creditos_sede_mes = creditos_sede

        creditos_sede_mes_validos = [c for c in creditos_sede_mes if getattr(c, 'id', None) in set_operativos]

        # 4. Capital Prestado, Recaudado y Saldo Actual
        prestado_sede = round(
            sum(float(getattr(c, 'monto_financiado', 0) or 0) for c in creditos_sede_mes_validos)
            + sum(total_inyecciones_credito(c.id, anio_param, mes_param) for c in creditos_sede_mes_validos),
            2
        )

        recaudado_sede = capital_recaudado_global_filtrado(ids_operativos_sede, anio_param, mes_param)
        saldo_actual_sede = round(sum(float(getattr(c, 'saldo_actual', 0) or 0) for c in creditos_sede_validos), 2)

        # 5. Interés Causado (Sincronizado con Tablas Detalladas)
        interes_causado_sede = 0.0
        if list_cuotas_anio:
            for q, c in list_cuotas_anio:
                if getattr(c, 'id', None) not in set_operativos:
                    continue
                if normalizar_sede_tabla(getattr(c, 'sede', None)) != s_norm:
                    continue
                q_f = fecha_solo_fecha(getattr(q, 'fecha_pago', None))
                if q_f:
                    if filtro_anio is not None and q_f.year != filtro_anio:
                        continue
                    if filtro_mes is not None and q_f.month != filtro_mes:
                        continue
                    interes_causado_sede += float(getattr(q, 'interes', 0) or 0)
        else:
            cuotas_sede_mes = cuotas_mes_por_sede_map.get(sede, [])
            cuotas_sede_validas = [(q, c) for q, c in cuotas_sede_mes if getattr(c, 'id', None) in set_operativos]
            interes_causado_sede = sum(float(getattr(q, 'interes', 0) or 0) for q, c in cuotas_sede_validas)

        interes_causado_sede = round(interes_causado_sede, 2)

        # 6. Mora Causada (Sincronizada con Tablas Detalladas)
        mora_causada_sede = 0.0
        if isinstance(map_mora_causada, dict) and map_mora_causada:
            for (s_k, a_k, m_k), v_k in map_mora_causada.items():
                if normalizar_sede_tabla(s_k) != s_norm:
                    continue
                if filtro_anio is not None and a_k != filtro_anio:
                    continue
                if filtro_mes is not None and m_k != filtro_mes:
                    continue
                mora_causada_sede += float(v_k or 0)
        else:
            f_anio_arg = None if es_anio_todos else filtro_anio
            f_mes_arg = None if es_mes_todos else filtro_mes
            mora_causada_sede = mora_causada_en_periodo(sede, f_anio_arg, f_mes_arg if f_anio_arg else None)

        mora_causada_sede = round(mora_causada_sede, 2)

        # 7. Interés Recaudado y Mora Recaudada (Sincronizados con Tablas Detalladas)
        interes_recaudado_sede = 0.0
        mora_recaudada_sede = 0.0

        if list_pagos_anio:
            for p in list_pagos_anio:
                cred = getattr(p, 'credito', None) or getattr(getattr(p, 'cuota', None), 'credito', None)
                cred_id = getattr(p, 'credito_id', None) or getattr(cred, 'id', None)
                if cred_id not in set_operativos:
                    continue

                p_f = fecha_solo_fecha(getattr(p, 'fecha', None))
                if p_f:
                    if filtro_anio is not None and p_f.year != filtro_anio:
                        continue
                    if filtro_mes is not None and p_f.month != filtro_mes:
                        continue

                    sede_raw = getattr(cred, 'sede', None) if cred else getattr(p, 'sede', None)
                    if normalizar_sede_tabla(sede_raw) == s_norm:
                        interes_recaudado_sede += float(getattr(p, 'valor_aplicado_interes', 0) or 0)
                        mora_recaudada_sede += float(getattr(p, 'valor_aplicado_mora', 0) or 0)
        else:
            pagos_sede_anio = pagos_por_sede_map.get(sede, [])
            pagos_sede_validos = [
                p for p in pagos_sede_anio
                if (getattr(p, 'credito_id', None) or getattr(getattr(p, 'cuota', None), 'credito_id', None)) in set_operativos
            ]
            interes_recaudado_sede = sum(float(getattr(p, 'valor_aplicado_interes', 0) or 0) for p in pagos_sede_validos)
            mora_recaudada_sede = sum(float(getattr(p, 'valor_aplicado_mora', 0) or 0) for p in pagos_sede_validos)

        interes_recaudado_sede = round(interes_recaudado_sede, 2)
        mora_recaudada_sede = round(mora_recaudada_sede, 2)

        # 8. Diferencias
        diferencia_interes_sede = round(interes_causado_sede - interes_recaudado_sede, 2)
        diferencia_mora_sede = round(mora_causada_sede - mora_recaudada_sede, 2)

        resumen_por_sede.append({
            'sede': sede,
            'total_prestado': prestado_sede,
            'total_recaudado': recaudado_sede,
            'saldo_actual': saldo_actual_sede,
            'interes_corriente_causado': interes_causado_sede,
            'interes_corriente_recaudado': interes_recaudado_sede,
            'mora_causada': mora_causada_sede,
            'mora_recaudada': mora_recaudada_sede,
            'diferencia_interes_corriente': diferencia_interes_sede,
            'diferencia_mora': diferencia_mora_sede,
            'diferencia_total': round(diferencia_interes_sede + diferencia_mora_sede, 2)
        })

    # ===============================
    # RESUMEN MENSUAL (Optimizado y Homologado)
    # ===============================
    resumen_mensual = []
    pagos_por_mes_map = defaultdict(list)
    for p in pagos_anio:
        pf = fecha_solo_fecha(p.fecha)
        if pf:
            pagos_por_mes_map[pf.month].append(p)

    cuotas_por_mes_map = defaultdict(list)
    for q, c in cuotas_anio:
        qf = fecha_solo_fecha(q.fecha_pago)
        if qf:
            cuotas_por_mes_map[qf.month].append((q, c))

    for mes in range(1, 13):
        pagos_mes = pagos_por_mes_map.get(mes, [])
        cuotas_mes = cuotas_por_mes_map.get(mes, [])
        abonos_mes = round(sum(total_abonos_credito(c.id, anio_seleccionado, mes) for c in creditos_filtrados), 2)

        interes_causado_mes = round(sum(q.interes or 0 for q, c in cuotas_mes), 2)
        
        mora_causada_mes = mora_causada_en_periodo(None, filtro_anio, mes)
        
        interes_recaudado_mes = round(sum(p.valor_aplicado_interes or 0 for p in pagos_mes), 2)
        mora_recaudada_mes = round(sum(p.valor_aplicado_mora or 0 for p in pagos_mes), 2)
        total_ingresos_mes = round(sum(p.valor or 0 for p in pagos_mes) + abonos_mes, 2)

        resumen_mensual.append({
            'mes': MESES_ES[mes],
            'interes_corriente_causado': interes_causado_mes,
            'interes_corriente_recaudado': interes_recaudado_mes,
            'mora_causada': mora_causada_mes,
            'mora_recaudada': mora_recaudada_mes,
            'diferencia_interes_corriente': round(interes_causado_mes - interes_recaudado_mes, 2),
            'diferencia_mora': round(mora_causada_mes - mora_recaudada_mes, 2),
            'total_ingresos': total_ingresos_mes
        })

    # ===============================
    # TABLAS DETALLADAS (Pre-agrupadas O(1))
    # ===============================
    set_operativos = set(ids_operativos)  # Búsqueda rápida O(1)

    # 1. Normalización limpia (sin hardcodeo de nombres ni alias específicos)
    def normalizar_sede_tabla(sede_raw):
        return str(sede_raw or '').upper().strip()

    sedes_encontradas = set()
    
    for q, c in cuotas_anio:
        if c.id in set_operativos and getattr(c, 'sede', None):
            sedes_encontradas.add(normalizar_sede_tabla(c.sede))

    for p in pagos_anio:
        cred = getattr(p, 'credito', None) or getattr(getattr(p, 'cuota', None), 'credito', None)
        cred_id = getattr(p, 'credito_id', None) or getattr(cred, 'id', None)
        if cred_id in set_operativos:
            sede_raw = getattr(cred, 'sede', None) if cred else getattr(p, 'sede', None)
            if sede_raw:
                sedes_encontradas.add(normalizar_sede_tabla(sede_raw))

    sedes_tabla = sorted(list(sedes_encontradas))

    int_causado_map = defaultdict(float)
    mora_causada_map = defaultdict(float)
    int_recaudado_map = defaultdict(float)
    mora_recaudada_map = defaultdict(float)

    for q, c in cuotas_anio:
        if c.id not in set_operativos:
            continue
        q_f = fecha_solo_fecha(q.fecha_pago)
        if q_f and (filtro_anio is None or q_f.year == filtro_anio):
            sede_norm = normalizar_sede_tabla(c.sede)
            int_causado_map[(sede_norm, q_f.month)] += float(q.interes or 0)

    for (s_k, a_k, m_k), v_k in mora_causada_mensual_map.items():
        if filtro_anio is not None and a_k != filtro_anio:
            continue
        sede_norm = normalizar_sede_tabla(s_k)
        mora_causada_map[(sede_norm, m_k)] += float(v_k or 0)

    # C. Interés y Mora Recaudados 
    for p in pagos_anio:
        cred = getattr(p, 'credito', None) or getattr(getattr(p, 'cuota', None), 'credito', None)
        cred_id = getattr(p, 'credito_id', None) or getattr(cred, 'id', None)

        if cred_id not in set_operativos:
            continue

        p_f = fecha_solo_fecha(p.fecha)
        if p_f and (filtro_anio is None or p_f.year == filtro_anio):
            sede_raw = getattr(cred, 'sede', None) if cred else getattr(p, 'sede', None)
            sede_norm = normalizar_sede_tabla(sede_raw)
            
            int_recaudado_map[(sede_norm, p_f.month)] += float(getattr(p, 'valor_aplicado_interes', 0) or 0)
            mora_recaudada_map[(sede_norm, p_f.month)] += float(getattr(p, 'valor_aplicado_mora', 0) or 0)

    def crear_tabla_por_mes(campo):
        tabla = []
        for mes in range(1, 13):
            fila = {'mes': MESES_ES[mes]}
            total = 0.0
            for sede in sedes_tabla:
                if campo == 'interes_causado':
                    valor = int_causado_map.get((sede, mes), 0.0)
                elif campo == 'interes_recaudado':
                    valor = int_recaudado_map.get((sede, mes), 0.0)
                elif campo == 'mora_causada':
                    valor = mora_causada_map.get((sede, mes), 0.0)
                elif campo == 'mora_recaudada':
                    valor = mora_recaudada_map.get((sede, mes), 0.0)
                else:
                    valor = 0.0

                valor = round(valor, 2)
                fila[sede] = valor
                total += valor
            fila['TOTAL'] = round(total, 2)
            tabla.append(fila)
        return tabla

    tabla_intereses_causados = crear_tabla_por_mes('interes_causado')
    tabla_intereses_recaudados = crear_tabla_por_mes('interes_recaudado')
    tabla_mora_causada = crear_tabla_por_mes('mora_causada')
    tabla_mora_recaudada = crear_tabla_por_mes('mora_recaudada')

    tabla_diferencia_intereses = []
    tabla_diferencia_mora = []

    for i in range(12):
        fila_int = {'mes': MESES_ES[i + 1]}
        fila_mora = {'mes': MESES_ES[i + 1]}
        total_int = 0.0
        total_mora = 0.0

        for sede in sedes_tabla:
            dif_int = round(tabla_intereses_causados[i][sede] - tabla_intereses_recaudados[i][sede], 2)
            dif_mora = round(tabla_mora_causada[i][sede] - tabla_mora_recaudada[i][sede], 2)
            fila_int[sede] = dif_int
            fila_mora[sede] = dif_mora
            total_int += dif_int
            total_mora += dif_mora

        fila_int['TOTAL'] = round(total_int, 2)
        fila_mora['TOTAL'] = round(total_mora, 2)
        tabla_diferencia_intereses.append(fila_int)
        tabla_diferencia_mora.append(fila_mora)

    def totales_tabla(filas):
        totales = {sede: round(sum(f.get(sede, 0.0) for f in filas), 2) for sede in sedes_tabla}
        totales['TOTAL'] = round(sum(f.get('TOTAL', 0.0) for f in filas), 2)
        return totales

    # ===============================
    # ANÁLISIS GLOBAL POR ESTADO DE CARTERA
    # ===============================
    volumen_activos = cap_activos = rec_activos = saldo_activos = 0
    volumen_mora = cap_mora = rec_mora = saldo_mora = mora_causada_total = 0
    volumen_liquidados = cap_liquidados = rec_liquidados = 0
    volumen_reest = cap_reest_limpio = saldo_reest_limpio = 0

    ids_activos, ids_mora, ids_liquidados, ids_reest = [], [], [], []

    for credito in creditos_filtrados:
        cuotas = cuotas_por_credito_dict.get(credito.id, [])
        
        # Capital Prestado Total
        monto_ini = float(getattr(credito, 'monto_financiado', 0) or 0)
        total_iny_hist = total_inyecciones_credito(credito.id)
        capital_total_credito = monto_ini + total_iny_hist

        # 1. Recaudo de capital proveniente de cuotas (pagos normales/parciales)
        cap_cuotas = calcular_capital_recaudado_individual_opt(credito.id, cuotas)

        # 2. Recaudo proveniente de abonos extraordinarios a capital
        monto_abonos_extra = float(
            abonos_map_global.get(credito.id, 0.0) or 
            total_abonos_credito(credito.id) or 0.0
        )

        # Recaudo total real combinando ambos flujos
        cap_rec_credito = round(cap_cuotas + monto_abonos_extra, 2)
        
        # Saldo pendiente real
        s_act = max(0.0, capital_total_credito - cap_rec_credito)

        # -----------------------------------------------------------------
        # 1. EVALUACIÓN PRIORITARIA: Crédito Reestructurado
        # -----------------------------------------------------------------
        estado_cred = str(getattr(credito, 'estado', '') or '').strip().upper()
        if estado_cred == 'REESTRUCTURADO':
            volumen_reest += 1
            cap_reest_limpio += capital_total_credito
            ids_reest.append(credito.id)
            
            # Cálculo de Capital Trasladado al momento de la reestructuración
            ultima_pagada = next((c for c in reversed(cuotas) if c.estado in ['PAGADA', 'LIQUIDADA']), None)
            val_cuota = 0
            if not ultima_pagada:
                primera_cuota = cuotas[0] if cuotas else None
                if primera_cuota:
                    val_cuota = float(getattr(primera_cuota, 'saldo_inicial', 0) or 0)
                if val_cuota <= 0:
                    val_cuota = capital_total_credito
            else:
                siguiente_cuota = next((c for c in cuotas if c.id > ultima_pagada.id), None)
                if siguiente_cuota:
                    val_cuota = float(getattr(siguiente_cuota, 'saldo_inicial', 0) or 0)
                if val_cuota <= 0:
                    val_cuota = capital_total_credito
                    
            saldo_reest_limpio += val_cuota
            continue  # Excluye el crédito de los demás estados

        # -----------------------------------------------------------------
        # 2. Créditos sin cuotas (Clasificados como Activos)
        # -----------------------------------------------------------------
        if not cuotas:
            volumen_activos += 1
            cap_activos += capital_total_credito
            rec_activos += cap_rec_credito
            saldo_activos += s_act
            ids_activos.append(credito.id)
            continue

        # -----------------------------------------------------------------
        # 3. Créditos Liquidados / Pagados
        # -----------------------------------------------------------------
        es_liquidado_total = all(c.estado in ['PAGADA', 'LIQUIDADA'] for c in cuotas) or s_act <= 0

        if es_liquidado_total:
            volumen_liquidados += 1
            cap_liquidados += capital_total_credito
            rec_liquidados += cap_rec_credito
            ids_liquidados.append(credito.id)

        # -----------------------------------------------------------------
        # 4. Créditos en Mora
        # -----------------------------------------------------------------
        elif any(c.estado == 'EN MORA' for c in cuotas):
            volumen_mora += 1
            cap_mora += capital_total_credito
            rec_mora += cap_rec_credito
            saldo_mora += s_act
            
            mora_cuotas = sum(
                float(getattr(c, 'mora_pend', 0) or getattr(c, 'valor_mora', 0) or getattr(c, 'interes_mora', 0) or 0)
                for c in cuotas if c.estado == 'EN MORA'
            )
            mora_causada_total += mora_cuotas
            ids_mora.append(credito.id)

        # -----------------------------------------------------------------
        # 5. Créditos Activos / Al Día
        # -----------------------------------------------------------------
        elif all(c.estado in ['PENDIENTE', 'PAGADA', 'ABONO', 'AL DIA'] for c in cuotas):
            volumen_activos += 1
            cap_activos += capital_total_credito
            rec_activos += cap_rec_credito
            saldo_activos += s_act
            ids_activos.append(credito.id)

        # -----------------------------------------------------------------
        # 6. Fallback a Reestructurados (Por descarte de estados de cuota)
        # -----------------------------------------------------------------
        else:
            volumen_reest += 1
            cap_reest_limpio += capital_total_credito
            ids_reest.append(credito.id)
            
            ultima_pagada = next((c for c in reversed(cuotas) if c.estado in ['PAGADA', 'LIQUIDADA']), None)
            val_cuota = 0
            if not ultima_pagada:
                primera_cuota = cuotas[0] if cuotas else None
                if primera_cuota:
                    val_cuota = float(getattr(primera_cuota, 'saldo_inicial', 0) or 0)
                if val_cuota <= 0:
                    val_cuota = capital_total_credito
            else:
                siguiente_cuota = next((c for c in cuotas if c.id > ultima_pagada.id), None)
                if siguiente_cuota:
                    val_cuota = float(getattr(siguiente_cuota, 'saldo_inicial', 0) or 0)
                if val_cuota <= 0:
                    val_cuota = capital_total_credito
                    
            saldo_reest_limpio += val_cuota


    # ===============================
    # ESTRUCTURA FINAL DEL ANÁLISIS DE CARTERA
    # ===============================
    analisis_cartera = {
        'activos': {
            'volumen': volumen_activos,
            'capital_financiado': round(cap_activos, 2),
            'capital_recaudado': round(rec_activos, 2),
            'capital_deben': round(saldo_activos, 2)
        },
        'mora': {
            'volumen': volumen_mora,
            'capital_financiado': round(cap_mora, 2),
            'capital_recaudado': round(rec_mora, 2),
            'capital_deben': round(saldo_mora, 2),
            'mora_a_la_fecha': round(mora_causada_total, 2)
        },
        'liquidados': {
            'volumen': volumen_liquidados,
            'capital_financiado': round(cap_liquidados, 2),
            'capital_recaudado': round(rec_liquidados, 2)
        },
        'reestructurados': {
            'volumen': volumen_reest,
            'capital_financiado': round(cap_reest_limpio, 2),
            'capital_trasladado': round(saldo_reest_limpio, 2)
        }
    }

    return {
        'resumen_general': resumen_general,
        'analisis_cartera': analisis_cartera,
        'resumen_por_sede': resumen_por_sede,
        'resumen_mensual': resumen_mensual,
        'tabla_intereses_causados': tabla_intereses_causados,
        'tabla_intereses_recaudados': tabla_intereses_recaudados,
        'tabla_mora_causada': tabla_mora_causada,
        'tabla_mora_recaudada': tabla_mora_recaudada,
        'tabla_diferencia_intereses': tabla_diferencia_intereses,
        'tabla_diferencia_mora': tabla_diferencia_mora,
        'totales_intereses_causados': totales_tabla(tabla_intereses_causados),
        'totales_intereses_recaudados': totales_tabla(tabla_intereses_recaudados),
        'totales_mora_causada': totales_tabla(tabla_mora_causada),
        'totales_mora_recaudada': totales_tabla(tabla_mora_recaudada),
        'totales_diferencia_intereses': totales_tabla(tabla_diferencia_intereses),
        'totales_diferencia_mora': totales_tabla(tabla_diferencia_mora),
        'labels_sedes': [f['sede'] for f in resumen_por_sede],
        'saldo_actual_sedes': [f['saldo_actual'] for f in resumen_por_sede],
        'total_prestado_sedes': [f['total_prestado'] for f in resumen_por_sede],
        'total_recaudado_sedes': [f['total_recaudado'] for f in resumen_por_sede],
        'interes_causado_sedes': [f['interes_corriente_causado'] for f in resumen_por_sede],
        'interes_recaudado_sedes': [f['interes_corriente_recaudado'] for f in resumen_por_sede],
        'mora_causada_sedes': [f['mora_causada'] for f in resumen_por_sede],
        'mora_recaudada_sedes': [f['mora_recaudada'] for f in resumen_por_sede],
        'diferencia_interes_sedes': [f['diferencia_interes_corriente'] for f in resumen_por_sede],
        'diferencia_mora_sedes': [f['diferencia_mora'] for f in resumen_por_sede],
        'labels_meses': [f['mes'] for f in resumen_mensual],
        'interes_causado_meses': [f['interes_corriente_causado'] for f in resumen_mensual],
        'interes_recaudado_meses': [f['interes_corriente_recaudado'] for f in resumen_mensual],
        'mora_causada_meses': [f['mora_causada'] for f in resumen_mensual],
        'mora_recaudada_meses': [f['mora_recaudada'] for f in resumen_mensual],
        'diferencia_interes_meses': [f['diferencia_interes_corriente'] for f in resumen_mensual],
        'diferencia_mora_meses': [f['diferencia_mora'] for f in resumen_mensual],
        'total_ingresos_meses': [f['total_ingresos'] for f in resumen_mensual]
    }

def calcular_capital_recaudado_individual(credito_id, lista_cuotas):
    cuota_ids = [c.id for c in lista_cuotas] if lista_cuotas else []
    pagos_map = defaultdict(float)

    if cuota_ids:
        query_pagos = db.session.query(
            Pago.cuota_id,
            db.func.coalesce(db.func.sum(Pago.valor), 0)
        ).filter(
            Pago.cuota_id.in_(cuota_ids),
            Pago.activo == True
        )
        # Filtro obligatorio para ignorar pagos reversados
        if hasattr(Pago, 'reversado'):
            query_pagos = query_pagos.filter(Pago.reversado == False)
            
        for q_id, val in query_pagos.group_by(Pago.cuota_id).all():
            pagos_map[q_id] = float(val or 0)

    total_cap_pagado = 0.0
    for c in lista_cuotas:
        pagos_cuota = pagos_map.get(c.id, 0.0)
        if pagos_cuota > 0:
            interes_cuota = float(getattr(c, 'interes', 0) or 0)
            cap_cuota = float(getattr(c, 'capital', 0) or 0)
            excedente_para_capital = max(0.0, pagos_cuota - interes_cuota)
            cap_efectivo_cuota = min(cap_cuota, excedente_para_capital)
            total_cap_pagado += cap_efectivo_cuota

    # Query de abonos con filtro estricto de activo y no reversado
    abonos_query = db.session.query(
        db.func.coalesce(db.func.sum(AbonoCapital.valor), 0)
    ).filter(
        AbonoCapital.credito_id == credito_id, 
        AbonoCapital.activo == True
    )
    if hasattr(AbonoCapital, 'reversado'):
        abonos_query = abonos_query.filter(AbonoCapital.reversado == False)

    abonos = abonos_query.scalar() or 0.0

    return round(total_cap_pagado + float(abonos), 2)

from datetime import date
from flask import render_template, request, session, redirect

@app.route('/reporte_financiero')
def reporte_financiero():
    if 'user' not in session:
        return redirect('/login')

    anio_actual = date.today().year
    
    # 1. Captura de parámetros desde la URL
    anio_str = request.args.get('anio', '').strip()
    anio_seleccionado = anio_str if anio_str else str(anio_actual)

    mes_str = request.args.get('mes', '').strip()
    mes_seleccionado_val = mes_str if mes_str else "TODOS"

    sede_seleccionada = request.args.get('sede', default='TODAS', type=str).strip().upper()

    # 2. Conversión de filtros numéricos
    anio_filtrado = None if anio_seleccionado == "TODOS" else (int(anio_seleccionado) if anio_seleccionado.isdigit() else anio_actual)
    mes_filtrado = None if mes_seleccionado_val == "TODOS" or not mes_seleccionado_val else (int(mes_seleccionado_val) if mes_seleccionado_val.isdigit() else None)

    # Análisis global
    datos = construir_datos_reporte(anio_filtrado, sede_seleccionada, mes_filtrado)

    # 3. Sedes disponibles normalizadas
    sedes_db = db.session.query(Credito.sede).distinct().all()
    sedes_base = set()
    for s in sedes_db:
        if s[0]:
            st = str(s[0]).strip().upper()
            sedes_base.add('CRV' if st in ['', 'SAS'] else st)
    sedes_disponibles = ['TODAS'] + sorted(list(sedes_base))

    meses_nombres = {
        "TODOS": "TODOS",
        1: 'ENERO', 2: 'FEBRERO', 3: 'MARZO', 4: 'ABRIL',
        5: 'MAYO', 6: 'JUNIO', 7: 'JULIO', 8: 'AGOSTO',
        9: 'SEPTIEMBRE', 10: 'OCTUBRE', 11: 'NOVIEMBRE', 12: 'DICIEMBRE'
    }

    anios_disponibles = ["TODOS"] + list(range(2022, anio_actual + 2))

    # =========================================================================
    # REPORTE ACUMULADO GENERAL (SIN REESTRUCTURADOS)
    # =========================================================================
    todos_creditos = Credito.query.all()

    # Identificación estricta de créditos o cuotas reestructuradas
    ids_reest_creditos = {c.id for c in todos_creditos if str(getattr(c, 'estado', '')).strip().upper() == 'REESTRUCTURADO'}
    ids_reest_cuotas = {
        row[0] for row in db.session.query(Cuota.credito_id)
        .filter(db.func.upper(Cuota.estado) == 'REESTRUCTURADO')
        .distinct().all()
    }
    ids_reestructurados_set = ids_reest_creditos.union(ids_reest_cuotas)

    # Selección de créditos según la sede seleccionada (excluyendo reestructurados)
    creditos_acumulados = []
    for c in todos_creditos:
        if c.id in ids_reestructurados_set or str(getattr(c, 'estado', '')).strip().upper() == 'REESTRUCTURADO':
            continue

        raw_sede = str(c.sede or '').strip().upper()
        s_norm = 'CRV' if raw_sede in ['', 'SAS'] else raw_sede
        if sede_seleccionada == 'TODAS' or s_norm == sede_seleccionada:
            creditos_acumulados.append(c)

    ids_acumulados = [c.id for c in creditos_acumulados]

    dict_inyecciones = {}
    dict_pagos_cuotas = {}
    dict_abonos = {}

    if ids_acumulados:
        # Inyecciones de capital
        dict_inyecciones = dict(
            db.session.query(
                InyeccionCapital.credito_id,
                db.func.coalesce(db.func.sum(InyeccionCapital.valor), 0)
            ).filter(InyeccionCapital.credito_id.in_(ids_acumulados))
            .group_by(InyeccionCapital.credito_id).all()
        )

        # A) Capital de cuotas completamente liquidadas (cierra migraciones o sin fila Pago)
        cuotas_salvadas = dict(
            db.session.query(
                Cuota.credito_id,
                db.func.coalesce(db.func.sum(Cuota.capital), 0)
            ).filter(
                Cuota.credito_id.in_(ids_acumulados),
                db.func.upper(Cuota.estado).in_(['PAGADO', 'LIQUIDADO', 'CANCELADO', 'PAGADA', 'LIQUIDADA', 'CANCELADA'])
            ).group_by(Cuota.credito_id).all()
        )

        # B) Recaudo real en la tabla Pago para cuotas no cerradas aún (pagos parciales/mora)
        pagos_parciales = dict(
            db.session.query(
                Cuota.credito_id,
                db.func.coalesce(
                    db.func.sum(
                        db.func.coalesce(Pago.valor_aplicado_capital, Pago.valor, 0)
                    ), 0
                )
            ).join(Pago, Pago.cuota_id == Cuota.id)
            .filter(
                Cuota.credito_id.in_(ids_acumulados),
                Pago.activo == True,
                Pago.reversado == False if hasattr(Pago, 'reversado') else True,
                db.func.upper(Cuota.estado).notin_(['PAGADO', 'LIQUIDADO', 'CANCELADO', 'PAGADA', 'LIQUIDADA', 'CANCELADA'])
            ).group_by(Cuota.credito_id).all()
        )

        # Combinar pagos de cuotas
        for cid in ids_acumulados:
            dict_pagos_cuotas[cid] = float(cuotas_salvadas.get(cid, 0)) + float(pagos_parciales.get(cid, 0))

        # Abonos extraordinarios directos a capital
        dict_abonos = dict(
            db.session.query(
                AbonoCapital.credito_id,
                db.func.coalesce(db.func.sum(AbonoCapital.valor), 0)
            ).filter(
                AbonoCapital.credito_id.in_(ids_acumulados),
                AbonoCapital.activo == True,
                AbonoCapital.reversado == False if hasattr(AbonoCapital, 'reversado') else True
            ).group_by(AbonoCapital.credito_id).all()
        )

    # Acumulación de métricas detalladas por sede
    acumulado_por_sede = {}

    for credito in creditos_acumulados:
        raw_sede = str(credito.sede or '').strip().upper()
        sede = 'CRV' if raw_sede in ['', 'SAS'] else raw_sede

        if sede not in acumulado_por_sede:
            acumulado_por_sede[sede] = {
                "sede": sede,
                "monto_financiado_base": 0.0,
                "total_inyecciones": 0.0,
                "total_prestamo": 0.0,        # Monto financiado base + Inyecciones
                "pagos_cuotas": 0.0,         # Recaudo acumulado en cuotas
                "pagos_abonos": 0.0,         # Abonos directos a capital
                "total_pagado": 0.0,         # pagos_cuotas + pagos_abonos
                "total_deben": 0.0           # total_prestamo - total_pagado
            }

        monto_base = float(credito.monto_financiado or 0)
        inyeccion_val = float(dict_inyecciones.get(credito.id, 0) or 0)
        pagos_cuota_val = float(dict_pagos_cuotas.get(credito.id, 0) or 0)
        abonos_capital_val = float(dict_abonos.get(credito.id, 0) or 0)

        total_prestamo_credito = round(monto_base + inyeccion_val, 2)
        total_pagado_credito = round(pagos_cuota_val + abonos_capital_val, 2)
        total_deben_credito = round(max(0.0, total_prestamo_credito - total_pagado_credito), 2)

        # Sumar a la sede
        acumulado_por_sede[sede]["monto_financiado_base"] += monto_base
        acumulado_por_sede[sede]["total_inyecciones"] += inyeccion_val
        acumulado_por_sede[sede]["total_prestamo"] += total_prestamo_credito
        acumulado_por_sede[sede]["pagos_cuotas"] += pagos_cuota_val
        acumulado_por_sede[sede]["pagos_abonos"] += abonos_capital_val
        acumulado_por_sede[sede]["total_pagado"] += total_pagado_credito
        acumulado_por_sede[sede]["total_deben"] += total_deben_credito

    reporte_acumulado = list(acumulado_por_sede.values())

    # Totales consolidados para el pie de tabla
    total_monto_base_acumulado = round(sum(f["monto_financiado_base"] for f in reporte_acumulado), 2)
    total_inyecciones_acumulado = round(sum(f["total_inyecciones"] for f in reporte_acumulado), 2)
    total_prestamo_acumulado = round(sum(f["total_prestamo"] for f in reporte_acumulado), 2)
    total_pagos_cuotas_acumulado = round(sum(f["pagos_cuotas"] for f in reporte_acumulado), 2)
    total_pagos_abonos_acumulado = round(sum(f["pagos_abonos"] for f in reporte_acumulado), 2)
    total_pagado_acumulado = round(sum(f["total_pagado"] for f in reporte_acumulado), 2)
    total_deben_acumulado = round(max(0.0, total_prestamo_acumulado - total_pagado_acumulado), 2)

    return render_template(
        'reporte_financiero.html',
        anio_actual=anio_actual,
        anio_seleccionado=anio_seleccionado,
        anios_disponibles=anios_disponibles,
        mes_seleccionado=mes_seleccionado_val,
        meses_nombres=meses_nombres,
        sede_seleccionada=sede_seleccionada,
        sedes_disponibles=sedes_disponibles,
        reporte_acumulado=reporte_acumulado,
        total_monto_base_acumulado=total_monto_base_acumulado,
        total_inyecciones_acumulado=total_inyecciones_acumulado,
        total_prestamo_acumulado=total_prestamo_acumulado,
        total_pagos_cuotas_acumulado=total_pagos_cuotas_acumulado,
        total_pagos_abonos_acumulado=total_pagos_abonos_acumulado,
        total_pagado_acumulado=total_pagado_acumulado,
        total_deben_acumulado=total_deben_acumulado,
        **datos
    )

from datetime import datetime, date

def imprimir_solo_creditos_al_dia():
    """
    Filtra, valida y muestra en la consola de manera ordenada únicamente 
    los créditos que se encuentran estrictamente AL DÍA, descartando mora, 
    pagados, liquidados o reestructurados.
    """
    hoy = date.today()
    creditos = Credito.query.all()

    contador_al_dia = 0
    suma_general=0.0

    for credito in creditos:
        cuotas = Cuota.query.filter_by(credito_id=credito.id).all()
        if not cuotas:
            continue

        # 1. Descartar créditos reestructurados
        if any(c.estado == 'REESTRUCTURADO' for c in cuotas):
            continue

        # 2. Descartar créditos completamente pagados o liquidados
        if all(c.estado in ['PAGADA', 'LIQUIDADA'] for c in cuotas):
            continue

        # 3. Verificar si tiene mora real o cuotas vencidas con saldo pendiente
        tiene_mora = any(
            c.estado == 'EN MORA' or (
                (c.fecha_pago.date() if isinstance(c.fecha_pago, datetime) else c.fecha_pago) < hoy
                and ((c.saldo_pendiente or 0) > 0 or (c.interes_mora or 0) > 0)
            )
            for c in cuotas
        )
        if tiene_mora:
            continue

        # 4. Calcular deuda pendiente a la fecha actual
        deuda_a_la_fecha = sum(
            (c.saldo_pendiente or 0) + (c.interes_mora or 0)
            for c in cuotas
            if (c.fecha_pago.date() if isinstance(c.fecha_pago, datetime) else c.fecha_pago) <= hoy
            and c.estado not in ['PAGADA', 'LIQUIDADA']
        )

        # Si hay saldo vencido a la fecha, no está al día
        if deuda_a_la_fecha > 0:
            continue

        # =========================================================================
        # SI PASA TODOS LOS FILTROS, ESTÁ AL DÍA: Calculamos inyecciones con tu método
        # =========================================================================
        total_inyecciones = sum(i.valor for i in credito.inyecciones_capital) if credito.inyecciones_capital else 0
        monto_base = float(credito.monto_financiado or credito.monto or 0)
        valor_total_con_inyecciones = monto_base + total_inyecciones

        suma_general +=valor_total_con_inyecciones

        contador_al_dia += 1
        pagare = getattr(credito, 'pagare', 'N/A')
        cliente = getattr(credito, 'cliente', 'N/A')
        sede = getattr(credito, 'sede', 'N/A')

@app.route('/probar_al_dia')
def probar_al_dia():
    imprimir_solo_creditos_al_dia()
    return "¡Revisa tu consola de Python/Flask para ver el listado impreso!"

from flask import request, redirect, session, send_file
from openpyxl import Workbook
from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from io import BytesIO
from datetime import date

@app.route('/reporte_financiero/excel')
def exportar_reporte_excel():
    if 'user' not in session:
        return redirect('/login')

    anio_actual = date.today().year

    # --- CORRECCIÓN DE CAPTURA DEL AÑO ---
    raw_anio = str(request.args.get('anio', default=anio_actual)).strip().upper()
    if raw_anio in ['TODOS', 'NONE', '']:
        anio_seleccionado = 'TODOS'
    else:
        try:
            anio_seleccionado = int(raw_anio)
        except (ValueError, TypeError):
            anio_seleccionado = anio_actual

    mes_seleccionado = request.args.get('mes', default='TODOS', type=str).strip().upper()
    sede_seleccionada = request.args.get('sede', default='TODAS', type=str).strip().upper()

    # Construcción de los datos con el valor correcto ('TODOS' o el año numérico)
    datos = construir_datos_reporte(anio_seleccionado, sede_seleccionada, mes_seleccionado)

    # --- OBTENCIÓN DINÁMICA DE SEDES ---
    lista_sedes = [item["sede"] for item in datos.get("resumen_por_sede", []) if item.get("sede") != "TODAS"]

    wb = Workbook()

    fill_header = PatternFill("solid", fgColor="0B2F4F")
    fill_sub = PatternFill("solid", fgColor="F0F6FF")
    fill_totales = PatternFill("solid", fgColor="E2E8F0")
    
    font_white = Font(name="Calibri", color="FFFFFF", bold=True, size=11)
    font_bold = Font(name="Calibri", bold=True, size=11)
    font_title = Font(name="Calibri", bold=True, size=14, color="0B2F4F")
    
    center = Alignment(horizontal="center", vertical="center")
    align_left = Alignment(horizontal="left", vertical="center")
    align_right = Alignment(horizontal="right", vertical="center")
    
    border_thin = Border(
        left=Side(style='thin', color='CBD5E1'),
        right=Side(style='thin', color='CBD5E1'),
        top=Side(style='thin', color='CBD5E1'),
        bottom=Side(style='thin', color='CBD5E1')
    )
    border_total = Border(
        top=Side(style='thin', color='000000'),
        bottom=Side(style='double', color='000000')
    )

    fmt_cop = '$ #,##0;($ #,##0);"-"'

    # Texto descriptivo dinámico del período
    if str(anio_seleccionado).upper() == 'TODOS' and mes_seleccionado == 'TODOS':
        texto_periodo = f"Consolidado Histórico General | Sede: {sede_seleccionada}"
    elif mes_seleccionado != 'TODOS':
        texto_periodo = f"Periodo: Mes {mes_seleccionado} - Año {anio_seleccionado} | Sede: {sede_seleccionada}"
    else:
        texto_periodo = f"Consolidado Anual {anio_seleccionado} | Sede: {sede_seleccionada}"

    # HOJA 1: RESUMEN GENERAL
    ws1 = wb.active
    ws1.title = "Resumen General"
    ws1.views.sheetView[0].showGridLines = True

    ws1["A1"] = "REPORTE FINANCIERO GERENCIAL"
    ws1["A1"].font = font_title
    ws1["A2"] = texto_periodo
    ws1["A2"].font = Font(name="Calibri", italic=True, size=10, color="475569")

    ws1["A4"], ws1["B4"] = "Concepto Indicador", "Valor"
    for c in ["A4", "B4"]:
        ws1[c].fill, ws1[c].font, ws1[c].alignment = fill_header, font_white, center

    r = datos.get("resumen_general", {})
    filas_general = [
        ("Total prestado", r.get("total_prestado", 0)),
        ("Total recaudado", r.get("total_recaudado", 0)),
        ("Saldo actual total", r.get("saldo_actual_total", 0)),
        ("Interés corriente causado", r.get("interes_corriente_causado", 0)),
        ("Interés corriente recaudado", r.get("interes_corriente_recaudado", 0)),
        ("Mora causada", r.get("mora_causada", 0)),
        ("Mora recaudada", r.get("mora_recaudada", 0)),
        ("Diferencia Total", r.get("diferencia_total", 0)),
    ]

    fila = 5
    for concepto, valor in filas_general:
        ws1[f"A{fila}"] = concepto
        ws1[f"B{fila}"] = valor
        ws1[f"A{fila}"].border = border_thin
        ws1[f"B{fila}"].border = border_thin
        ws1[f"B{fila}"].number_format = fmt_cop
        if concepto == "Diferencia Total":
            ws1[f"A{fila}"].font = ws1[f"B{fila}"].font = font_bold
            ws1[f"A{fila}"].fill = ws1[f"B{fila}"].fill = fill_sub
        fila += 1

    # HOJA 2: POR SEDE
    ws2 = wb.create_sheet("Por Sede")
    ws2.views.sheetView[0].showGridLines = True
    ws2["A1"] = f"Resumen por Sede ({texto_periodo})"
    ws2["A1"].font = font_title

    headers_sede = [
        "Sede", "Total Prestado", "Total Recaudado", "Saldo Actual",
        "Int. Causado", "Int. Recaudado", "Mora Causada", "Mora Recaudada", "Diferencia Total"
    ]
    ws2.row_dimensions[3].height = 24
    for col_idx, text in enumerate(headers_sede, 1):
        cell = ws2.cell(row=3, column=col_idx, value=text)
        cell.fill, cell.font, cell.alignment = fill_header, font_white, center

    fila = 4
    tot_p = tot_r = tot_s = tot_ic = tot_ir = tot_mc = tot_mr = tot_d = 0
    for item in datos.get("resumen_por_sede", []):
        tot_p += item.get("total_prestado", 0)
        tot_r += item.get("total_recaudado", 0)
        tot_s += item.get("saldo_actual", 0)
        tot_ic += item.get("interes_corriente_causado", 0)
        tot_ir += item.get("interes_corriente_recaudado", 0)
        tot_mc += item.get("mora_causada", 0)
        tot_mr += item.get("mora_recaudada", 0)
        tot_d += item.get("diferencia_total", 0)

        valores = [
            item.get("sede", ""), item.get("total_prestado", 0), item.get("total_recaudado", 0),
            item.get("saldo_actual", 0), item.get("interes_corriente_causado", 0),
            item.get("interes_corriente_recaudado", 0), item.get("mora_causada", 0),
            item.get("mora_recaudada", 0), item.get("diferencia_total", 0)
        ]
        for col_idx, val in enumerate(valores, 1):
            cell = ws2.cell(row=fila, column=col_idx, value=val)
            cell.border = border_thin
            if col_idx == 1:
                cell.alignment, cell.font = align_left, font_bold
            else:
                cell.number_format, cell.alignment = fmt_cop, align_right
        fila += 1

    totales_sede = ["TOTALES", tot_p, tot_r, tot_s, tot_ic, tot_ir, tot_mc, tot_mr, tot_d]
    for col_idx, val in enumerate(totales_sede, 1):
        cell = ws2.cell(row=fila, column=col_idx, value=val)
        cell.font, cell.fill, cell.border = font_bold, fill_totales, border_total
        cell.alignment = align_left if col_idx == 1 else align_right
        if col_idx > 1:
            cell.number_format = fmt_cop

    # DETALLES ANUALES (SI CORRESPONDE)
    if mes_seleccionado == 'TODOS':
        if "resumen_mensual" in datos:
            ws3 = wb.create_sheet("Resumen Mensual")
            ws3.views.sheetView[0].showGridLines = True
            
            titulo_resumen_m = (
                "Resumen Consolidado Mensual - Histórico" 
                if str(anio_seleccionado).upper() == 'TODOS' 
                else f"Resumen Consolidado Mensual - Año {anio_seleccionado}"
            )
            ws3["A1"] = titulo_resumen_m
            ws3["A1"].font = font_title

            headers_mes = [
                "Mes", "Int. Causado", "Int. Recaudado", "Mora Causada", 
                "Mora Recaudada", "Dif. Interés", "Dif. Mora", "Total Ingresos"
            ]
            ws3.row_dimensions[3].height = 24
            for col_idx, text in enumerate(headers_mes, 1):
                cell = ws3.cell(row=3, column=col_idx, value=text)
                cell.fill, cell.font, cell.alignment = fill_header, font_white, center

            fila = 4
            for item in datos["resumen_mensual"]:
                valores = [
                    item.get("mes", ""), item.get("interes_corriente_causado", 0),
                    item.get("interes_corriente_recaudado", 0), item.get("mora_causada", 0),
                    item.get("mora_recaudada", 0), item.get("diferencia_interes_corriente", 0),
                    item.get("diferencia_mora", 0), item.get("total_ingresos", 0)
                ]
                for col_idx, val in enumerate(valores, 1):
                    cell = ws3.cell(row=fila, column=col_idx, value=val)
                    cell.border = border_thin
                    if col_idx == 1:
                        cell.alignment, cell.font = align_left, font_bold
                    else:
                        cell.number_format, cell.alignment = fmt_cop, align_right
                fila += 1

        # FUNCIÓN AUXILIAR CON CONSTRUCCIÓN DINÁMICA DE MATRIZ
        def agregar_matriz_excel_dinamica(ws, titulo, filas, totales, fila_inicio, sedes):
            ws.cell(row=fila_inicio, column=1, value=titulo).font = Font(name="Calibri", bold=True, size=12, color="0B2F4F")
            fila_inicio += 1
            
            headers = ["Mes"] + sedes + ["TOTAL"]
            ws.row_dimensions[fila_inicio].height = 20
            for col_idx, h in enumerate(headers, 1):
                cell = ws.cell(row=fila_inicio, column=col_idx, value=h)
                cell.fill, cell.font, cell.alignment = fill_header, font_white, center
            
            fila_inicio += 1
            for f in filas:
                ws.cell(row=fila_inicio, column=1, value=f.get("mes", "")).font = font_bold
                ws.cell(row=fila_inicio, column=1).alignment = align_left
                
                # Iteración dinámica por cada sede
                for i, s in enumerate(sedes, start=2):
                    c = ws.cell(row=fila_inicio, column=i, value=f.get(s, 0))
                    c.number_format, c.alignment, c.border = fmt_cop, align_right, border_thin
                
                # Columna TOTAL
                col_total = len(sedes) + 2
                c_tot = ws.cell(row=fila_inicio, column=col_total, value=f.get("TOTAL", 0))
                c_tot.number_format, c_tot.alignment, c_tot.border = fmt_cop, align_right, border_thin
                c_tot.font, c_tot.fill = font_bold, fill_sub
                
                fila_inicio += 1

            # Fila de Totales Generales
            ws.cell(row=fila_inicio, column=1, value="TOTALES").font = font_bold
            ws.cell(row=fila_inicio, column=1).alignment = align_left
            ws.cell(row=fila_inicio, column=1).fill, ws.cell(row=fila_inicio, column=1).border = fill_totales, border_total

            for i, s in enumerate(sedes, start=2):
                c = ws.cell(row=fila_inicio, column=i, value=totales.get(s, 0))
                c.number_format, c.alignment = fmt_cop, align_right
                c.font, c.fill, c.border = font_bold, fill_totales, border_total

            col_total = len(sedes) + 2
            c_tot = ws.cell(row=fila_inicio, column=col_total, value=totales.get("TOTAL", 0))
            c_tot.number_format, c_tot.alignment = fmt_cop, align_right
            c_tot.font, c_tot.fill, c_tot.border = font_bold, fill_totales, border_total

            return fila_inicio + 3

        ws_detalles = wb.create_sheet("Detalle Mensual por Sede")
        ws_detalles.views.sheetView[0].showGridLines = True
        
        row_curr = 1
        tablas_config = [
            ("tabla_intereses_causados", "totales_intereses_causados", "1. Intereses Corrientes Causados por Sede"),
            ("tabla_intereses_recaudados", "totales_intereses_recaudados", "2. Intereses Corrientes Recaudados por Sede"),
            ("tabla_mora_causada", "totales_mora_causada", "3. Mora Causada por Sede"),
            ("tabla_mora_recaudada", "totales_mora_recaudada", "4. Mora Recaudada por Sede"),
            ("tabla_diferencia_intereses", "totales_diferencia_intereses", "5. Diferencia de Intereses Corrientes por Sede"),
            ("tabla_diferencia_mora", "totales_diferencia_mora", "6. Diferencia de Mora por Sede")
        ]

        for clave_tabla, clave_totales, titulo in tablas_config:
            if clave_tabla in datos:
                row_curr = agregar_matriz_excel_dinamica(
                    ws_detalles, titulo, datos[clave_tabla], datos.get(clave_totales, {}), row_curr, lista_sedes
                )

    # AUTO-AJUSTE ANCHO COLUMNAS
    for ws in wb.worksheets:
        for col in ws.columns:
            max_len = 0
            col_letter = get_column_letter(col[0].column)
            for cell in col:
                if cell.value is not None and not (cell.row in [1, 2] and cell.column == 1):
                    max_len = max(max_len, len(str(cell.value)))
            ws.column_dimensions[col_letter].width = max(max_len + 4, 15)

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return send_file(
        output, 
        as_attachment=True, 
        download_name=f"reporte_financiero_{anio_seleccionado}_{mes_seleccionado}_{sede_seleccionada}.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

@app.route('/reporte_financiero/pdf')
def exportar_reporte_pdf():
    if 'user' not in session:
        return redirect('/login')

    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image, PageBreak
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    import os
    from io import BytesIO
    from datetime import date

    anio_actual = date.today().year
    
    # 1. CAPTURA SEGURA DEL PARÁMETRO 'anio'
    # Si viene un número (ej. "2024"), se convierte a int; si viene "TODOS", se mantiene como 'TODOS'
    raw_anio = request.args.get('anio', default=str(anio_actual), type=str).strip().upper()
    anio_seleccionado = int(raw_anio) if raw_anio.isdigit() else 'TODOS'
    
    mes_seleccionado = request.args.get('mes', default='TODOS', type=str).strip().upper()
    sede_seleccionada = request.args.get('sede', default='TODAS', type=str).strip().upper()

    # Se construyen los datos según la combinación de filtros seleccionados
    datos = construir_datos_reporte(anio_seleccionado, sede_seleccionada, mes_seleccionado)

    # --- OBTENCIÓN DINÁMICA DE SEDES ---
    lista_sedes = [item["sede"] for item in datos.get("resumen_por_sede", []) if item.get("sede") != "TODAS"]

    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=landscape(letter), rightMargin=25, leftMargin=25, topMargin=25, bottomMargin=25)
    styles = getSampleStyleSheet()

    azul_principal = colors.HexColor("#0b2f4f")
    gris_oscuro = colors.HexColor("#1f2937")
    gris_claro = colors.HexColor("#f4f7fb")
    borde = colors.HexColor("#cbd5e1")
    fondo_tarjeta_suave = colors.HexColor("#f0f6ff")
    texto_tarjeta_titulo = colors.HexColor("#475569")
    texto_tarjeta_valor = colors.HexColor("#0b2f4f")

    titulo_style = ParagraphStyle("T1", parent=styles["Title"], fontSize=20, textColor=azul_principal, alignment=TA_CENTER)
    subtitulo_style = ParagraphStyle("S1", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#334155"), alignment=TA_CENTER)
    seccion_style = ParagraphStyle("SEC", parent=styles["Heading2"], fontSize=12, textColor=azul_principal, spaceBefore=8, spaceAfter=6)
    normal_style = ParagraphStyle("N1", parent=styles["Normal"], fontSize=8, textColor=gris_oscuro)
    cell_right = ParagraphStyle("CR", parent=styles["Normal"], fontSize=8, textColor=gris_oscuro, alignment=TA_RIGHT)
    cell_left = ParagraphStyle("CL", parent=styles["Normal"], fontSize=8, textColor=gris_oscuro, alignment=TA_LEFT)
    cell_header = ParagraphStyle("CH", parent=styles["Normal"], fontSize=8, textColor=colors.white, alignment=TA_CENTER)

    elementos = []

    def agregar_encabezado():
        logo_path = os.path.join(app.static_folder, "logo.png")
        logo = Image(logo_path, width=85, height=50) if os.path.exists(logo_path) else ""
        empresa = Paragraph("""
            <b>CONSTRUCCIONES Y URBANIZACIONES S.A.S</b><br/>
            NIT: 901.527.083-2 | TEL: 311 414 5843<br/>
            AV. AMBALÁ N° 27-136 - PISO 3 (IBAGUÉ - TOLIMA)
        """, normal_style)
        
        # Etiqueta de período dinámica según los filtros activos
        if anio_seleccionado == 'TODOS':
            texto_periodo = f"Histórico General (Todos los Años) - Sede: {sede_seleccionada}"
        elif mes_seleccionado != 'TODOS':
            texto_periodo = f"Mes: {mes_seleccionado} - Año: {anio_seleccionado} - Sede: {sede_seleccionada}"
        else:
            texto_periodo = f"Consolidado Anual: {anio_seleccionado} - Sede: {sede_seleccionada}"

        titulo = Paragraph("REPORTE FINANCIERO GERENCIAL", titulo_style)
        subtitulo = Paragraph(texto_periodo, subtitulo_style)

        tabla_header = Table([[logo, [titulo, subtitulo], empresa]], colWidths=[110, 420, 210])
        tabla_header.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (0, 0), (0, 0), "LEFT"),
            ("ALIGN", (1, 0), (1, 0), "CENTER"),
            ("ALIGN", (2, 0), (2, 0), "RIGHT"),
            ("LINEBELOW", (0, 0), (-1, -1), 1, azul_principal),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        elementos.append(tabla_header)
        elementos.append(Spacer(1, 10))

    def card(titulo, valor):
        return [
            Paragraph(f"<b>{titulo}</b>", ParagraphStyle('CT', parent=normal_style, fontSize=7, textColor=texto_tarjeta_titulo, alignment=TA_CENTER)),
            Paragraph(f"<b>{formato_cop(valor)}</b>", ParagraphStyle('CV', parent=normal_style, fontSize=10, textColor=texto_tarjeta_valor, alignment=TA_CENTER))
        ]

    def tabla_resumen_general():
        r = datos["resumen_general"]
        data_kpis = [
            [card("TOTAL PRESTADO", r.get("total_prestado", 0)), card("TOTAL RECAUDADO", r.get("total_recaudado", 0)), card("SALDO ACTUAL TOTAL", r.get("saldo_actual_total", 0)), card("INTERÉS CAUSADO", r.get("interes_corriente_causado", 0))],
            [card("INTERÉS RECAUDADO", r.get("interes_corriente_recaudado", 0)), card("MORA CAUSADA", r.get("mora_causada", 0)), card("MORA RECAUDADA", r.get("mora_recaudada", 0)), card("DIFERENCIA TOTAL", r.get("diferencia_total", 0))]
        ]
        t_kpis = Table(data_kpis, colWidths=[182, 182, 182, 182], rowHeights=[38, 38])
        t_kpis.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), fondo_tarjeta_suave),
            ("BOX", (0, 0), (-1, -1), 0.5, borde),
            ("INNERGRID", (0, 0), (-1, -1), 3, colors.white),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        elementos.append(Paragraph("Resumen General de Indicadores", seccion_style))
        elementos.append(t_kpis)
        elementos.append(Spacer(1, 10))

    def tabla_normal(titulo, headers, filas, col_widths=None):
        elementos.append(Paragraph(titulo, seccion_style))
        data = [headers] + filas
        if col_widths is None:
            col_widths = [82] * len(headers)

        t = Table(data, repeatRows=1, colWidths=col_widths)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), azul_principal),
            ("GRID", (0, 0), (-1, -1), 0.5, borde),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, gris_claro]),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e2e8f0")),
        ]))
        elementos.append(t)
        elementos.append(Spacer(1, 10))

    def filas_tabla_detalle_dinamica(filas, sedes):
        resultado = []
        for f in filas:
            col_etiqueta = f.get('mes', f.get('anio', ''))
            fila_p = [Paragraph(f"<b>{col_etiqueta}</b>", cell_left)]
            for s in sedes:
                fila_p.append(Paragraph(formato_cop(f.get(s, 0)), cell_right))
            fila_p.append(Paragraph(f"<b>{formato_cop(f.get('TOTAL', 0))}</b>", cell_right))
            resultado.append(fila_p)
        return resultado

    def agregar_tabla_detalle_dinamica(titulo, filas, totales, sedes, nombre_columna_inicial="Mes"):
        headers_def = [nombre_columna_inicial] + sedes + ["TOTAL"]
        headers_p = [Paragraph(f"<b>{h}</b>", cell_header) for h in headers_def]
        
        cuerpo = filas_tabla_detalle_dinamica(filas, sedes)
        
        totales_p = [Paragraph("<b>TOTALES</b>", cell_left)]
        for s in sedes:
            totales_p.append(Paragraph(f"<b>{formato_cop(totales.get(s, 0))}</b>", cell_right))
        totales_p.append(Paragraph(f"<b>{formato_cop(totales.get('TOTAL', 0))}</b>", cell_right))
        
        cuerpo.append(totales_p)

        ancho_total_disponible = 742
        ancho_inicial = 90
        columnas_numericas = len(sedes) + 1
        ancho_col_num = (ancho_total_disponible - ancho_inicial) / columnas_numericas
        col_widths = [ancho_inicial] + [ancho_col_num] * columnas_numericas

        tabla_normal(titulo, headers_p, cuerpo, col_widths)

    # ---------------------------------------------------------
    # PÁGINA 1: RESUMEN GENERAL Y RESUMEN POR SEDE
    # ---------------------------------------------------------
    agregar_encabezado()
    tabla_resumen_general()

    filas_sede = []
    tot_p = tot_r = tot_s = tot_ic = tot_ir = tot_mc = tot_mr = tot_d = 0

    for item in datos.get("resumen_por_sede", []):
        tot_p += item.get("total_prestado", 0)
        tot_r += item.get("total_recaudado", 0)
        tot_s += item.get("saldo_actual", 0)
        tot_ic += item.get("interes_corriente_causado", 0)
        tot_ir += item.get("interes_corriente_recaudado", 0)
        tot_mc += item.get("mora_causada", 0)
        tot_mr += item.get("mora_recaudada", 0)
        tot_d += item.get("diferencia_total", 0)

        filas_sede.append([
            Paragraph(f"<b>{item['sede']}</b>", cell_left),
            Paragraph(formato_cop(item.get("total_prestado", 0)), cell_right),
            Paragraph(formato_cop(item.get("total_recaudado", 0)), cell_right),
            Paragraph(formato_cop(item.get("saldo_actual", 0)), cell_right),
            Paragraph(formato_cop(item.get("interes_corriente_causado", 0)), cell_right),
            Paragraph(formato_cop(item.get("interes_corriente_recaudado", 0)), cell_right),
            Paragraph(formato_cop(item.get("mora_causada", 0)), cell_right),
            Paragraph(formato_cop(item.get("mora_recaudada", 0)), cell_right),
            Paragraph(formato_cop(item.get("diferencia_total", 0)), cell_right),
        ])

    filas_sede.append([
        Paragraph("<b>TOTALES</b>", cell_left),
        Paragraph(f"<b>{formato_cop(tot_p)}</b>", cell_right),
        Paragraph(f"<b>{formato_cop(tot_r)}</b>", cell_right),
        Paragraph(f"<b>{formato_cop(tot_s)}</b>", cell_right),
        Paragraph(f"<b>{formato_cop(tot_ic)}</b>", cell_right),
        Paragraph(f"<b>{formato_cop(tot_ir)}</b>", cell_right),
        Paragraph(f"<b>{formato_cop(tot_mc)}</b>", cell_right),
        Paragraph(f"<b>{formato_cop(tot_mr)}</b>", cell_right),
        Paragraph(f"<b>{formato_cop(tot_d)}</b>", cell_right),
    ])

    headers_sede = ["Sede", "Prestado", "Recaudado", "Saldo", "Int. Causado", "Int. Recaudado", "Mora Causada", "Mora Recaudada", "Dif. Total"]
    headers_sede_p = [Paragraph(f"<b>{h}</b>", cell_header) for h in headers_sede]
    tit_tabla = f"Resumen por Sede ({mes_seleccionado} {anio_seleccionado})" if mes_seleccionado != 'TODOS' else "Resumen Consolidado por Sede"
    tabla_normal(tit_tabla, headers_sede_p, filas_sede, [80, 81, 81, 81, 81, 81, 81, 81, 81])

    # ---------------------------------------------------------
    # CASO A: HISTÓRICO DE TODOS LOS AÑOS (anio == 'TODOS')
    # ---------------------------------------------------------
    if anio_seleccionado == 'TODOS' and "resumen_anual" in datos:
        elementos.append(PageBreak())
        agregar_encabezado()

        filas_anio = []
        for item in datos["resumen_anual"]:
            filas_anio.append([
                Paragraph(f"<b>{item['anio']}</b>", cell_left),
                Paragraph(formato_cop(item.get("interes_corriente_causado", 0)), cell_right),
                Paragraph(formato_cop(item.get("interes_corriente_recaudado", 0)), cell_right),
                Paragraph(formato_cop(item.get("mora_causada", 0)), cell_right),
                Paragraph(formato_cop(item.get("mora_recaudada", 0)), cell_right),
                Paragraph(formato_cop(item.get("diferencia_interes_corriente", 0)), cell_right),
                Paragraph(formato_cop(item.get("diferencia_mora", 0)), cell_right),
                Paragraph(f"<b>{formato_cop(item.get('total_ingresos', 0))}</b>", cell_right),
            ])

        headers_anio = ["Año", "Int. Causado", "Int. Recaudado", "Mora Causada", "Mora Recaudada", "Dif. Interés", "Dif. Mora", "Ingresos"]
        headers_anio_p = [Paragraph(f"<b>{h}</b>", cell_header) for h in headers_anio]
        tabla_normal("Resumen Consolidado por Años", headers_anio_p, filas_anio, [90, 91, 91, 91, 91, 91, 91, 92])

        tablas_config = [
            ("tabla_intereses_causados", "totales_intereses_causados", "Intereses Corrientes Causados por Sede (Años)", True),
            ("tabla_intereses_recaudados", "totales_intereses_recaudados", "Intereses Corrientes Recaudados por Sede (Años)", False),
            ("tabla_mora_causada", "totales_mora_causada", "Mora Causada por Sede (Años)", True),
            ("tabla_mora_recaudada", "totales_mora_recaudada", "Mora Recaudada por Sede (Años)", False),
            ("tabla_diferencia_intereses", "totales_diferencia_intereses", "Diferencia de Intereses Corrientes por Sede (Años)", True),
            ("tabla_diferencia_mora", "totales_diferencia_mora", "Diferencia de Mora por Sede (Años)", False)
        ]

        for clave_tabla, clave_totales, titulo, salto_pagina in tablas_config:
            if clave_tabla in datos:
                if salto_pagina:
                    elementos.append(PageBreak())
                    agregar_encabezado()
                agregar_tabla_detalle_dinamica(titulo, datos[clave_tabla], datos.get(clave_totales, {}), lista_sedes, nombre_columna_inicial="Año")

    # ---------------------------------------------------------
    # CASO B: CONSOLIDADO ANUAL DE UN AÑO ESPECÍFICO (mes == 'TODOS')
    # ---------------------------------------------------------
    elif mes_seleccionado == 'TODOS' and "resumen_mensual" in datos:
        elementos.append(PageBreak())
        agregar_encabezado()

        filas_mes = []
        for item in datos["resumen_mensual"]:
            filas_mes.append([
                Paragraph(f"<b>{item['mes']}</b>", cell_left),
                Paragraph(formato_cop(item.get("interes_corriente_causado", 0)), cell_right),
                Paragraph(formato_cop(item.get("interes_corriente_recaudado", 0)), cell_right),
                Paragraph(formato_cop(item.get("mora_causada", 0)), cell_right),
                Paragraph(formato_cop(item.get("mora_recaudada", 0)), cell_right),
                Paragraph(formato_cop(item.get("diferencia_interes_corriente", 0)), cell_right),
                Paragraph(formato_cop(item.get("diferencia_mora", 0)), cell_right),
                Paragraph(f"<b>{formato_cop(item.get('total_ingresos', 0))}</b>", cell_right),
            ])

        headers_mes = ["Mes", "Int. Causado", "Int. Recaudado", "Mora Causada", "Mora Recaudada", "Dif. Interés", "Dif. Mora", "Ingresos"]
        headers_mes_p = [Paragraph(f"<b>{h}</b>", cell_header) for h in headers_mes]
        tabla_normal("Resumen Consolidado Mensual", headers_mes_p, filas_mes, [90, 91, 91, 91, 91, 91, 91, 92])

        tablas_config = [
            ("tabla_intereses_causados", "totales_intereses_causados", "Intereses Corrientes Causados por Sede", True),
            ("tabla_intereses_recaudados", "totales_intereses_recaudados", "Intereses Corrientes Recaudados por Sede", False),
            ("tabla_mora_causada", "totales_mora_causada", "Mora Causada por Sede", True),
            ("tabla_mora_recaudada", "totales_mora_recaudada", "Mora Recaudada por Sede", False),
            ("tabla_diferencia_intereses", "totales_diferencia_intereses", "Diferencia de Intereses Corrientes por Sede", True),
            ("tabla_diferencia_mora", "totales_diferencia_mora", "Diferencia de Mora por Sede", False)
        ]

        for clave_tabla, clave_totales, titulo, salto_pagina in tablas_config:
            if clave_tabla in datos:
                if salto_pagina:
                    elementos.append(PageBreak())
                    agregar_encabezado()
                agregar_tabla_detalle_dinamica(titulo, datos[clave_tabla], datos.get(clave_totales, {}), lista_sedes, nombre_columna_inicial="Mes")

    doc.build(elementos)
    output.seek(0)
    return send_file(
        output, 
        as_attachment=True, 
        download_name=f"reporte_financiero_{anio_seleccionado}_{mes_seleccionado}_{sede_seleccionada}.pdf",
        mimetype="application/pdf"
    )

import calendar
from collections import defaultdict
from datetime import date, datetime, timedelta
from flask import redirect, render_template, request, session
from sqlalchemy.orm import joinedload


def fecha_solo_fecha(val):
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    return val


def sede_normalizada(sede):
    if not sede:
        return 'CRV'
    sede = str(sede).strip().upper()
    if sede == 'SAS':
        return 'CRV'
    return sede


@app.route('/dashboard_gerencial')
def dashboard_gerencial():
    if 'user' not in session:
        return redirect('/login')

    hoy = date.today()
    anio_actual = hoy.year
    mes_actual = hoy.month

    # 1. PARSEO Y NORMALIZACIÓN DE FILTROS
    raw_anio = str(
        request.args.get('anio', default=anio_actual)
    ).strip().upper()
    raw_mes = str(
        request.args.get('mes', default=mes_actual)
    ).strip().upper()
    sede_seleccionada = str(
        request.args.get('sede', default='TODAS')
    ).strip().upper()

    filtro_anio = None
    if raw_anio not in ['TODOS', 'NONE', '']:
        try:
            filtro_anio = int(raw_anio)
        except (ValueError, TypeError):
            filtro_anio = None

    filtro_mes = None
    if raw_mes not in ['TODOS', 'NONE', '']:
        meses_map = {
            'ENERO': 1,
            'FEBRERO': 2,
            'MARZO': 3,
            'ABRIL': 4,
            'MAYO': 5,
            'JUNIO': 6,
            'JULIO': 7,
            'AGOSTO': 8,
            'SEPTIEMBRE': 9,
            'OCTUBRE': 10,
            'NOVIEMBRE': 11,
            'DICIEMBRE': 12,
        }
        filtro_mes = (
            int(raw_mes) if raw_mes.isdigit() else meses_map.get(raw_mes, None)
        )

    anio_seleccionado = 'TODOS' if filtro_anio is None else filtro_anio
    mes_seleccionado = 'TODOS' if filtro_mes is None else filtro_mes

    # Mapeo de nombres de meses
    meses_nombres = {
        'TODOS': 'TODOS LOS MESES',
        1: 'ENERO',
        2: 'FEBRERO',
        3: 'MARZO',
        4: 'ABRIL',
        5: 'MAYO',
        6: 'JUNIO',
        7: 'JULIO',
        8: 'AGOSTO',
        9: 'SEPTIEMBRE',
        10: 'OCTUBRE',
        11: 'NOVIEMBRE',
        12: 'DICIEMBRE',
    }

    # 2. SEDES DISPONIBLES
    sedes_db = db.session.query(Credito.sede).distinct().all()
    sedes_base = sorted(
        list(set([sede_normalizada(s[0]) for s in sedes_db if s[0]]))
    )
    if not sedes_base:
        sedes_base = ['CRV']

    sedes_filtradas = (
        sedes_base
        if sede_seleccionada in ['TODAS', 'TODOS', '']
        else [sede_seleccionada]
    )

    creditos = Credito.query.all()
    creditos_filtrados = [
        c for c in creditos if sede_normalizada(c.sede) in sedes_filtradas
    ]
    ids_creditos_filtrados = [c.id for c in creditos_filtrados]
    creditos_map = {c.id: c for c in creditos_filtrados}

    # -------------------------------------------------------------------------
    # 3. PRECARGA MASIVA DE INYECCIONES Y ABONOS
    # -------------------------------------------------------------------------
    inyecciones_query = db.session.query(
        InyeccionCapital.credito_id,
        db.extract('year', InyeccionCapital.fecha).label('anio'),
        db.extract('month', InyeccionCapital.fecha).label('mes'),
        db.func.sum(InyeccionCapital.valor),
    )
    if ids_creditos_filtrados:
        inyecciones_query = inyecciones_query.filter(
            InyeccionCapital.credito_id.in_(ids_creditos_filtrados)
        )

    inyecciones_rows = inyecciones_query.group_by(
        InyeccionCapital.credito_id,
        db.extract('year', InyeccionCapital.fecha),
        db.extract('month', InyeccionCapital.fecha),
    ).all()

    inyecciones_map = defaultdict(float)
    inyecciones_map_global = defaultdict(float)
    for cid, anio_i, mes_i, val in inyecciones_rows:
        v = float(val or 0)
        inyecciones_map_global[cid] += v
        if anio_i and mes_i:
            inyecciones_map[(cid, int(anio_i), int(mes_i))] += v
        if anio_i:
            inyecciones_map[(cid, int(anio_i), None)] += v

    def total_inyecciones_credito(credito_id, anio=None, mes=None):
        a_int = int(anio) if anio and str(anio).upper() != 'TODOS' else None
        m_int = int(mes) if mes and str(mes).upper() != 'TODOS' else None
        if a_int and m_int:
            return round(inyecciones_map.get((credito_id, a_int, m_int), 0.0), 2)
        elif a_int:
            return round(inyecciones_map.get((credito_id, a_int, None), 0.0), 2)
        return round(inyecciones_map_global.get(credito_id, 0.0), 2)

    abonos_query = db.session.query(
        AbonoCapital.credito_id,
        db.extract('year', AbonoCapital.fecha).label('anio'),
        db.extract('month', AbonoCapital.fecha).label('mes'),
        db.func.sum(AbonoCapital.valor),
    ).filter(AbonoCapital.activo == True)

    if hasattr(AbonoCapital, 'reversado'):
        abonos_query = abonos_query.filter(AbonoCapital.reversado == False)
    if ids_creditos_filtrados:
        abonos_query = abonos_query.filter(
            AbonoCapital.credito_id.in_(ids_creditos_filtrados)
        )

    abonos_rows = abonos_query.group_by(
        AbonoCapital.credito_id,
        db.extract('year', AbonoCapital.fecha),
        db.extract('month', AbonoCapital.fecha),
    ).all()

    abonos_map = defaultdict(float)
    abonos_map_global = defaultdict(float)
    for cid, anio_a, mes_a, val in abonos_rows:
        v = float(val or 0)
        abonos_map_global[cid] += v
        if anio_a and mes_a:
            abonos_map[(cid, int(anio_a), int(mes_a))] += v
        if anio_a:
            abonos_map[(cid, int(anio_a), None)] += v

    def total_abonos_credito(credito_id, anio=None, mes=None):
        a_int = int(anio) if anio and str(anio).upper() != 'TODOS' else None
        m_int = int(mes) if mes and str(mes).upper() != 'TODOS' else None
        if a_int and m_int:
            return round(abonos_map.get((credito_id, a_int, m_int), 0.0), 2)
        elif a_int:
            return round(abonos_map.get((credito_id, a_int, None), 0.0), 2)
        return round(abonos_map_global.get(credito_id, 0.0), 2)

    cuotas_por_credito_dict = defaultdict(list)
    if ids_creditos_filtrados:
        todas_cuotas = Cuota.query.filter(
            Cuota.credito_id.in_(ids_creditos_filtrados)
        ).all()
        for q in todas_cuotas:
            cuotas_por_credito_dict[q.credito_id].append(q)

    # -------------------------------------------------------------------------
    # 4. EXCLUSIÓN DE REESTRUCTURADOS
    # -------------------------------------------------------------------------
    ids_reest_creditos = {
        c.id
        for c in creditos_filtrados
        if str(getattr(c, 'estado', '')).strip().upper() == 'REESTRUCTURADO'
        or getattr(c, 'reestructurado', False)
    }
    ids_reest_cuotas = set()
    if ids_creditos_filtrados:
        ids_reest_cuotas = {
            row[0]
            for row in db.session.query(Cuota.credito_id)
            .join(Credito, Cuota.credito_id == Credito.id)
            .filter(
                db.func.upper(Cuota.estado) == 'REESTRUCTURADO',
                Credito.id.in_(ids_creditos_filtrados),
            )
            .distinct()
            .all()
        }
    ids_reest_set = ids_reest_creditos.union(ids_reest_cuotas)
    ids_operativos = [
        cid for cid in ids_creditos_filtrados if cid not in ids_reest_set
    ]
    set_operativos = set(ids_operativos)

    # -------------------------------------------------------------------------
    # 5. PAGOS Y CUOTAS DEL PERÍODO
    # -------------------------------------------------------------------------
    pagos_query = (
        db.session.query(Pago)
        .options(joinedload(Pago.cuota).joinedload(Cuota.credito))
        .join(Cuota, Pago.cuota_id == Cuota.id)
        .filter(
            Pago.activo == True,
            Cuota.credito_id.in_(ids_operativos) if ids_operativos else False,
        )
    )
    if hasattr(Pago, 'reversado'):
        pagos_query = pagos_query.filter(Pago.reversado == False)
    if filtro_anio is not None:
        pagos_query = pagos_query.filter(
            db.extract('year', Pago.fecha) == filtro_anio
        )
    if filtro_mes is not None:
        pagos_query = pagos_query.filter(
            db.extract('month', Pago.fecha) == filtro_mes
        )
    pagos_anio = pagos_query.distinct(Pago.id).all()

    cuotas_query = (
        db.session.query(Cuota, Credito)
        .join(Credito, Cuota.credito_id == Credito.id)
        .filter(Credito.id.in_(ids_operativos) if ids_operativos else False)
    )
    if filtro_anio is not None:
        cuotas_query = cuotas_query.filter(
            db.extract('year', Cuota.fecha_pago) == filtro_anio
        )
    if filtro_mes is not None:
        cuotas_query = cuotas_query.filter(
            db.extract('month', Cuota.fecha_pago) == filtro_mes
        )
    cuotas_anio = cuotas_query.all()

    # -------------------------------------------------------------------------
    # 6. CÁLCULO DE TOTAL PRESTADO, RECAUDADO Y SALDO ACTUAL
    # -------------------------------------------------------------------------
    query_prestado = db.session.query(
        db.func.coalesce(db.func.sum(Credito.monto_financiado), 0)
    ).filter(Credito.id.in_(ids_operativos) if ids_operativos else False)
    if filtro_anio:
        query_prestado = query_prestado.filter(
            db.extract('year', Credito.fecha_creacion) == filtro_anio
        )
    if filtro_mes and filtro_anio:
        query_prestado = query_prestado.filter(
            db.extract('month', Credito.fecha_creacion) == filtro_mes
        )

    total_prestado_creditos = query_prestado.scalar() or 0
    total_inyecciones = sum(
        total_inyecciones_credito(cid, anio_seleccionado, mes_seleccionado)
        for cid in ids_operativos
    )
    total_prestado_global = round(
        float(total_prestado_creditos) + float(total_inyecciones), 2
    )

    def capital_recaudado_global_filtrado(lista_ids, anio=None, mes=None):
        if not lista_ids:
            return 0.0
        es_historico = not filtro_anio and not filtro_mes
        if es_historico:
            valor_cuotas_cap = (
                db.session.query(
                    db.func.coalesce(db.func.sum(Cuota.capital), 0)
                )
                .filter(
                    Cuota.credito_id.in_(lista_ids),
                    Cuota.estado.in_(['PAGADA', 'LIQUIDADA']),
                )
                .scalar()
                or 0.0
            )
            abonos = sum(abonos_map_global[cid] for cid in lista_ids)
            return round(float(valor_cuotas_cap) + float(abonos), 2)
        else:
            query_pagos_cap = (
                db.session.query(
                    db.func.coalesce(db.func.sum(Cuota.capital), 0)
                )
                .join(Pago, Pago.cuota_id == Cuota.id)
                .filter(
                    Cuota.credito_id.in_(lista_ids), Pago.activo == True
                )
            )
            if hasattr(Pago, 'reversado'):
                query_pagos_cap = query_pagos_cap.filter(Pago.reversado == False)
            if filtro_anio:
                query_pagos_cap = query_pagos_cap.filter(
                    db.extract('year', Pago.fecha) == filtro_anio
                )
            if filtro_mes:
                query_pagos_cap = query_pagos_cap.filter(
                    db.extract('month', Pago.fecha) == filtro_mes
                )

            total_abonos_periodo = sum(
                total_abonos_credito(cid, anio, mes) for cid in lista_ids
            )
            return round(
                (query_pagos_cap.scalar() or 0.0) + float(total_abonos_periodo),
                2,
            )

    recaudo_capital_global = capital_recaudado_global_filtrado(
        ids_operativos, anio_seleccionado, mes_seleccionado
    )

    interes_recaudado_global = round(
        sum(
            p.valor_aplicado_interes or 0
            for p in pagos_anio
            if getattr(p, 'cuota', None)
            and p.cuota.credito_id not in ids_reest_set
        ),
        2,
    )

    mora_recaudada_global = round(
        sum(
            p.valor_aplicado_mora or 0
            for p in pagos_anio
            if getattr(p, 'cuota', None)
            and p.cuota.credito_id not in ids_reest_set
        ),
        2,
    )

    total_recaudado_global = round(
        recaudo_capital_global
        + interes_recaudado_global
        + mora_recaudada_global,
        2,
    )

    saldo_actual_total = round(
        db.session.query(
            db.func.coalesce(db.func.sum(Credito.saldo_actual), 0)
        )
        .filter(Credito.id.in_(ids_operativos))
        .scalar()
        if ids_operativos
        else 0,
        2,
    )

    # -------------------------------------------------------------------------
    # 7. CONSTRUCCIÓN DE RESUMEN DE FLUJO POR SEDE (IGUAL AL REPORTE FINANCIERO)
    # -------------------------------------------------------------------------
    creditos_por_sede_map = defaultdict(list)
    creditos_mes_por_sede_map = defaultdict(list)
    for c in creditos_filtrados:
        if str(getattr(c, 'estado', 'ACTIVO')).strip().upper() != 'REESTRUCTURADO':
            s_norm = sede_normalizada(c.sede)
            creditos_por_sede_map[s_norm].append(c)

            f_c = fecha_solo_fecha(
                getattr(c, 'fecha_inicio', None)
                or getattr(c, 'fecha_creacion', None)
                or getattr(c, 'fecha', None)
            )
            if f_c and f_c.year == filtro_anio:
                if filtro_mes is None or f_c.month == filtro_mes:
                    creditos_mes_por_sede_map[s_norm].append(c)

    datos_sedes_flujo = []
    for sede in sedes_filtradas:
        s_norm = sede_normalizada(sede)
        creditos_sede = creditos_por_sede_map.get(sede, [])
        creditos_sede_validos = [
            c for c in creditos_sede if getattr(c, 'id', None) in set_operativos
        ]
        ids_operativos_sede = [c.id for c in creditos_sede_validos]

        if filtro_anio is None and filtro_mes is None:
            creditos_sede_mes = creditos_sede
        else:
            creditos_sede_mes = creditos_mes_por_sede_map.get(sede, [])
            if not creditos_sede_mes and filtro_anio is None:
                creditos_sede_mes = creditos_sede

        creditos_sede_mes_validos = [
            c for c in creditos_sede_mes if getattr(c, 'id', None) in set_operativos
        ]

        prestado_sede = round(
            sum(
                float(getattr(c, 'monto_financiado', 0) or 0)
                for c in creditos_sede_mes_validos
            )
            + sum(
                total_inyecciones_credito(c.id, filtro_anio, filtro_mes)
                for c in creditos_sede_mes_validos
            ),
            2,
        )

        recaudo_cap_sede = capital_recaudado_global_filtrado(
            ids_operativos_sede, filtro_anio, filtro_mes
        )

        recaudo_int_sede = round(
            sum(
                float(getattr(p, 'valor_aplicado_interes', 0) or 0)
                for p in pagos_anio
                if (
                    getattr(p, 'credito_id', None)
                    or getattr(getattr(p, 'cuota', None), 'credito_id', None)
                )
                in set(ids_operativos_sede)
            ),
            2,
        )

        recaudo_mora_sede = round(
            sum(
                float(getattr(p, 'valor_aplicado_mora', 0) or 0)
                for p in pagos_anio
                if (
                    getattr(p, 'credito_id', None)
                    or getattr(getattr(p, 'cuota', None), 'credito_id', None)
                )
                in set(ids_operativos_sede)
            ),
            2,
        )

        recaudo_tot_sede = round(
            recaudo_cap_sede + recaudo_int_sede + recaudo_mora_sede, 2
        )

        datos_sedes_flujo.append({
            'sede': sede,
            'total_prestado': prestado_sede,
            'recaudo_capital': recaudo_cap_sede,
            'recaudo_interes': recaudo_int_sede,
            'recaudo_mora': recaudo_mora_sede,
            'recaudo_total': recaudo_tot_sede,
        })

    # -------------------------------------------------------------------------
    # 8. CONSTRUCCIÓN DE ESTRUCTURAS FINALES PARA EL DASHBOARD
    # -------------------------------------------------------------------------
    stock = {
        'cartera_activa': 0,
        'saldo_total_cobrar': saldo_actual_total,  
        'creditos_al_dia': 0,
        'creditos_en_mora': 0,
        'creditos_reestructurados': len(ids_reest_set),
        'creditos_cancelados': 0,
        'clientes_2_cuotas': 0,
        'clientes_mas_3_cuotas': 0,
        'cartera_critica_monto': 0.0,
        'mora_acumulada_hoy': 0.0,
        'indice_morosidad': 0.0,
        'tasa_incobrabilidad': 0.0,
        'sede_mayor_mora': 'SIN DATOS',
        'sede_mas_al_dia': 'SIN DATOS',
    }

    mora_por_sede_map = {}
    al_dia_por_sede_map = {}
    creditos_operativos = [c for c in creditos_filtrados if c.id in set_operativos]

    for c in creditos_operativos:
        c_cuotas = cuotas_por_credito_dict.get(c.id, [])
        if not c_cuotas:
            continue

        cuotas_activas = [
            q
            for q in c_cuotas
            if str(getattr(q, 'estado', '')).strip().upper()
            not in ['PAGADA', 'LIQUIDADA', 'REESTRUCTURADO']
        ]

        if not cuotas_activas:
            stock['creditos_cancelados'] += 1
            continue

        stock['cartera_activa'] += 1

        mora_c = sum(
            float(getattr(q, 'interes_mora', 0) or 0) for q in cuotas_activas
        )
        stock['mora_acumulada_hoy'] += mora_c

        sede_c = c.sede or 'SIN SEDE'
        mora_por_sede_map[sede_c] = mora_por_sede_map.get(sede_c, 0.0) + mora_c

        cuotas_vencidas_list = []
        for q in c_cuotas:
            est = str(getattr(q, 'estado', '')).strip().upper()
            if est in ['PAGADA', 'LIQUIDADA', 'REESTRUCTURADO']:
                continue

            f_venc = fecha_solo_fecha(
                getattr(q, 'fecha_vencimiento', None)
                or getattr(q, 'fecha_pago', None)
            )
            if est == 'EN MORA' or (f_venc and f_venc < hoy):
                cuotas_vencidas_list.append(q)

        num_vencidas = len(cuotas_vencidas_list)

        if num_vencidas > 0:
            stock['creditos_en_mora'] += 1
            deuda_vencida = round(
                sum(
                    (float(getattr(q, 'saldo_pendiente', 0) or 0))
                    + (float(getattr(q, 'interes_mora', 0) or 0))
                    for q in cuotas_vencidas_list
                ),
                2,
            )

            if num_vencidas == 2:
                stock['clientes_2_cuotas'] += 1
            elif num_vencidas >= 3:
                stock['clientes_mas_3_cuotas'] += 1
                stock['cartera_critica_monto'] += deuda_vencida
        else:
            stock['creditos_al_dia'] += 1
            al_dia_por_sede_map[sede_c] = (
                al_dia_por_sede_map.get(sede_c, 0) + 1
            )

    if mora_por_sede_map:
        stock['sede_mayor_mora'] = max(
            mora_por_sede_map, key=mora_por_sede_map.get
        )

    if al_dia_por_sede_map:
        stock['sede_mas_al_dia'] = max(
            al_dia_por_sede_map, key=al_dia_por_sede_map.get
        )

    if stock['cartera_activa'] > 0:
        stock['indice_morosidad'] = round(
            (stock['creditos_en_mora'] / stock['cartera_activa']) * 100, 1
        )

    if stock['saldo_total_cobrar'] > 0:
        stock['tasa_incobrabilidad'] = round(
            (stock['cartera_critica_monto'] / stock['saldo_total_cobrar'])
            * 100,
            1,
        )

    flujo = {
        'total_prestado': total_prestado_global,  # $671.906.670 sincronizado
        'recaudo_capital': recaudo_capital_global,  # $62.932.687 sincronizado
        'recaudo_interes': interes_recaudado_global,  # $25.680.133 sincronizado
        'recaudo_mora': mora_recaudada_global,  # $869.691 sincronizado
        'recaudo_total': total_recaudado_global,  # $89.482.511 sincronizado
        'cei': 0.0,
        'dso': 0.0,
    }

    base_cobranza = flujo['recaudo_total'] + stock['cartera_critica_monto']
    if base_cobranza > 0:
        flujo['cei'] = round((flujo['recaudo_total'] / base_cobranza) * 100, 1)

    if flujo['recaudo_total'] > 0:
        flujo['dso'] = round(
            (stock['saldo_total_cobrar'] / flujo['recaudo_total']) * 30, 1
        )

    # -------------------------------------------------------------------------
    # 9. COMPARATIVO CON PERÍODO ANTERIOR (MoM)
    # -------------------------------------------------------------------------
    anio_prev = None
    mes_prev = None

    if isinstance(filtro_mes, int):
        if filtro_mes == 1:
            anio_prev = (filtro_anio - 1) if isinstance(filtro_anio, int) else None
            mes_prev = 12
        else:
            anio_prev = filtro_anio
            mes_prev = filtro_mes - 1
    elif isinstance(filtro_anio, int) and filtro_mes is None:
        anio_prev = filtro_anio - 1
        mes_prev = None

    recaudo_prev = 0.0
    if ids_operativos and (anio_prev is not None or mes_prev is not None):
        q_prev = db.session.query(Pago).join(Cuota, Pago.cuota_id == Cuota.id).filter(
            Pago.activo == True,
            Cuota.credito_id.in_(ids_operativos)
        )
        if hasattr(Pago, 'reversado'):
            q_prev = q_prev.filter(Pago.reversado == False)
        if anio_prev is not None:
            q_prev = q_prev.filter(db.extract('year', Pago.fecha) == anio_prev)
        if mes_prev is not None:
            q_prev = q_prev.filter(db.extract('month', Pago.fecha) == mes_prev)

        pagos_prev_list = q_prev.distinct(Pago.id).all()
        for p in pagos_prev_list:
            v_c = float(getattr(p, 'valor_aplicado_capital', 0) or getattr(p, 'capital', 0) or 0)
            v_i = float(getattr(p, 'valor_aplicado_interes', 0) or getattr(p, 'interes', 0) or 0)
            v_m = float(getattr(p, 'valor_aplicado_mora', 0) or getattr(p, 'mora', 0) or 0)
            recaudo_prev += (v_c + v_i + v_m)

    diff_recaudo = round(flujo['recaudo_total'] - recaudo_prev, 2)
    pct_recaudo = round(((diff_recaudo / recaudo_prev) * 100), 1) if recaudo_prev > 0 else (100.0 if flujo['recaudo_total'] > 0 else 0.0)

    nombre_mes_actual_str = meses_nombres.get(mes_seleccionado, str(mes_seleccionado))
    nombre_mes_prev_str = meses_nombres.get(mes_prev, str(mes_prev)) if mes_prev else ('AÑO ANTERIOR' if anio_prev else 'N/A')

    comparativo = {
        'periodo_actual_label': f"{nombre_mes_actual_str} {anio_seleccionado}",
        'periodo_prev_label': f"{nombre_mes_prev_str} {anio_prev}" if anio_prev else "N/A",
        'recaudo_actual': flujo['recaudo_total'],
        'recaudo_prev': round(recaudo_prev, 2),
        'diff_recaudo': diff_recaudo,
        'pct_recaudo': pct_recaudo
    }

    return render_template(
        'dashboard_gerencial.html',
        stock=stock,
        flujo=flujo,
        datos_sedes_flujo=datos_sedes_flujo,
        comparativo=comparativo,
        hoy=hoy,
        anio_actual=anio_actual,
        mes_actual=mes_actual,
        anio_seleccionado=anio_seleccionado,
        mes_seleccionado=mes_seleccionado,
        sede_seleccionada=sede_seleccionada,
        anios_disponibles=['TODOS'] + list(range(2024, anio_actual + 2)),
        meses_disponibles=meses_nombres,
        sedes_disponibles=['TODAS'] + sedes_base
    )

from flask import render_template, redirect, session
from datetime import date, datetime

@app.route('/extracto_credito/<int:credito_id>')
def extracto_credito(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)
    actualizar_mora_credito(credito)
    db.session.commit()

    cuotas = Cuota.query.filter_by(credito_id=credito.id).order_by(Cuota.numero).all()
    cuotas_ids = [c.id for c in cuotas]

    total_inyecciones = sum(i.valor for i in credito.inyecciones_capital) if credito.inyecciones_capital else 0
    valor_total = (credito.monto_financiado or 0) + total_inyecciones
    
    # Identificar la cuota activa (primera no pagada) y extraer su saldo_inicial exacto
    cuota_referencia_saldo = next(
        (c for c in cuotas if c.estado != 'PAGADO' and round(c.saldo_pendiente or 0, 2) > 0),
        None
    )    
    saldo_actual_extracto = cuota_referencia_saldo.saldo_inicial if cuota_referencia_saldo else 0

    hoy = date.today()

    cuotas_exigibles_hoy = []
    for cuota in cuotas:
        fecha_cuota = cuota.fecha_pago.date() if isinstance(cuota.fecha_pago, datetime) else cuota.fecha_pago
        if cuota.estado in ['PENDIENTE', 'EN MORA'] and fecha_cuota <= hoy:
            cuotas_exigibles_hoy.append(cuota)

    cuota_pendiente_total = round(
        sum((cuota.saldo_pendiente or 0) for cuota in cuotas_exigibles_hoy),
        2
    )

    mora_total = round(
        sum((cuota.interes_mora or 0) for cuota in cuotas_exigibles_hoy),
        2
    )

    deuda_total_fecha = round(cuota_pendiente_total + mora_total, 2)

    pagos = []
    if cuotas_ids:
        # FILTRO CORRECTO: Excluir pagos inactivados o reversados
        pagos_query = Pago.query.filter(
            Pago.cuota_id.in_(cuotas_ids),
            Pago.activo == True
        )
        
        # Validación de la columna 'reversado'
        if hasattr(Pago, 'reversado'):
            pagos_query = pagos_query.filter(Pago.reversado == False)

        pagos = pagos_query.order_by(Pago.fecha.desc()).all()

    
    abonos_directos = AbonoCapital.query.filter_by(credito_id=credito.id, activo=True, reversado=False).all() if 'AbonoCapital' in globals() else []
    total_abonos_directos = round(sum(a.valor or 0 for a in abonos_directos), 2)

    cuotas_pagadas = [c for c in cuotas if c.estado in ['PAGADA', 'PAGADO', 'LIQUIDADA']]
    total_interes_pagado = round(sum(c.interes or 0 for c in cuotas_pagadas), 2)
    total_capital_pagado = round(sum(c.capital or 0 for c in cuotas_pagadas), 2)
    total_mora_pagada = round(sum(p.valor_aplicado_mora or 0 for p in pagos), 2)
    total_prepago_capital = round(sum(p.valor_aplicado_prepago_capital or 0 for p in pagos) + total_abonos_directos, 2)

    # El Total Pagado es la suma de los 4 conceptos abonados
    total_pagado = round(
        total_interes_pagado + total_capital_pagado + total_mora_pagada + total_prepago_capital, 
        2
    )

    if all(c.estado in ['PAGADA', 'LIQUIDADA'] for c in cuotas) and cuotas:
        estado_credito = 'CANCELADO'
    elif any(c.estado == 'EN MORA' for c in cuotas):
        estado_credito = 'EN MORA'
    else:
        estado_credito = 'AL DÍA'

    return render_template(
        'extracto_credito.html',
        credito=credito,
        cuotas=cuotas,
        pagos=pagos,
        total_pagado=total_pagado,
        total_interes_pagado=total_interes_pagado,
        total_capital_pagado=total_capital_pagado,
        total_mora_pagada=total_mora_pagada,
        total_prepago_capital=total_prepago_capital,
        valor_total=valor_total,
        saldo_actual_extracto=saldo_actual_extracto,
        deuda_total_fecha=deuda_total_fecha,
        estado_credito=estado_credito
    )

@app.route('/ver_recibo_pago/<int:pago_id>')
def ver_recibo_pago(pago_id):
    if 'user' not in session:
        return redirect('/login')

    pago = Pago.query.get_or_404(pago_id)
    cuota = Cuota.query.get_or_404(pago.cuota_id)
    credito = Credito.query.get_or_404(cuota.credito_id)
    cliente = credito

    mora_aplicada = round(pago.valor_aplicado_mora or 0, 2)

    if mora_aplicada <= 0:
        mora_aplicada = round(pago.mora_generada_al_pago or 0, 2)

    if pago.tipo_pago == 'LIQUIDACION_TOTAL':
        saldo_pendiente_credito = 0

    elif pago.observacion == 'ABONO A CAPITAL':
        saldo_pendiente_credito = round((credito.saldo_actual or 0), 2)

    elif cuota.estado in ['PAGADA', 'LIQUIDADA'] or pago.valor_aplicado_capital > 0:
        siguiente_cuota = Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.numero > cuota.numero
        ).order_by(Cuota.numero.asc()).first()
        saldo_pendiente_credito = round((siguiente_cuota.saldo_inicial or 0), 2) if siguiente_cuota else 0

    else:
        saldo_pendiente_credito = round((credito.saldo_actual or 0), 2)

    return render_template(
        'recibo_pago.html',
        pago=pago,
        cuota=cuota,
        credito=credito,
        cliente=cliente,
        saldo_pendiente_credito=saldo_pendiente_credito,
        mora_aplicada=mora_aplicada
    )

@app.route('/ver_recibo_deuda_fecha/<int:credito_id>')
def ver_recibo_deuda_fecha(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)

    pagos_param = request.args.get('pagos', '').strip()
    if not pagos_param:
        return redirect(f'/ver_cuotas/{credito.id}')

    ids = [int(item.strip()) for item in pagos_param.split(',') if item.isdigit()]


    pagos = Pago.query.filter(Pago.id.in_(ids)).order_by(Pago.id.asc()).all()

    filas = []
    total_pagado = 0
    observacion_general=""

    if pagos:
        observacion_general=pagos[0].observacion or ""

    for pago in pagos:
        cuota = Cuota.query.get(pago.cuota_id)
        if not cuota:
            continue

        filas.append({
            'cuota_numero': cuota.numero,
            'valor_cuota': cuota.valor_cuota,
            'valor_pagado': pago.valor,
            'medio_pago': pago.medio_pago,
            'mora_aplicada': pago.valor_aplicado_mora or 0
        })
        total_pagado += round(pago.valor or 0, 2)

    return render_template(
        'recibo_deuda_fecha.html',
        credito=credito,
        pagos=pagos,
        filas=filas,
        total_pagado=round(total_pagado, 2),
        observacion=observacion_general
    )

@app.route('/extracto_credito_pdf/<int:credito_id>')
def extracto_credito_pdf(credito_id):
    if 'user' not in session:
        return redirect('/login')

    from io import BytesIO
    from datetime import date
    from flask import send_file
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.units import cm

    def money(valor):
        try:
            return "$ {:,.0f}".format(float(valor or 0)).replace(",", ".")
        except:
            return "$ 0"

    def fecha(valor):
        try:
            return valor.strftime('%d/%m/%Y') if valor else ""
        except:
            return ""

    credito = Credito.query.get_or_404(credito_id)

    actualizar_mora_credito(credito)
    db.session.commit()

    cuotas = Cuota.query.filter_by(
        credito_id=credito.id
    ).order_by(Cuota.numero.asc()).all()

    cuotas_ids = [c.id for c in cuotas]

    pagos = []
    if cuotas_ids:
        pagos = Pago.query.filter(
            Pago.cuota_id.in_(cuotas_ids),
            Pago.tipo_pago != 'ABONO_CAPITAL'
        ).order_by(Pago.fecha.desc()).all()

    abonos_capital = AbonoCapital.query.filter_by(
        credito_id=credito.id
    ).order_by(AbonoCapital.fecha.desc()).all()

    inyecciones = InyeccionCapital.query.filter_by(
        credito_id=credito.id
    ).order_by(InyeccionCapital.numero_cuota.asc()).all()

    cuotas_dict = {c.id: c for c in cuotas}

    total_pagado = round(sum((p.valor or 0) for p in pagos), 2)
    total_interes = round(sum((p.valor_aplicado_interes or 0) for p in pagos), 2)
    total_capital = round(sum((p.valor_aplicado_capital or 0) for p in pagos), 2)
    total_mora_pagada = round(sum((p.valor_aplicado_mora or 0) for p in pagos), 2)
    total_prepago = round(sum((p.valor_aplicado_prepago_capital or 0) for p in pagos), 2)
    total_abonos = round(sum((a.valor or 0) for a in abonos_capital), 2)
    total_inyectado = round(sum((i.valor or 0) for i in inyecciones), 2)

    deuda_total = round(sum((c.total_cobro or 0) for c in cuotas if c.estado in ['PENDIENTE', 'EN MORA', 'ABONO']), 2)
    mora_total = round(sum((c.interes_mora or 0) for c in cuotas), 2)

    estado_credito = 'EN MORA' if any(c.estado == 'EN MORA' for c in cuotas) else 'AL DÍA'

    buffer = BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=28,
        leftMargin=28,
        topMargin=24,
        bottomMargin=24
    )

    styles = getSampleStyleSheet()

    titulo_style = ParagraphStyle(
        'TituloExtracto',
        parent=styles['Title'],
        fontSize=18,
        textColor=colors.HexColor('#082A4D'),
        alignment=1,
        spaceAfter=4
    )

    normal_center = ParagraphStyle(
        'NormalCenter',
        parent=styles['BodyText'],
        fontSize=8,
        alignment=1,
        leading=10
    )

    seccion_style = ParagraphStyle(
        'Seccion',
        parent=styles['Heading2'],
        fontSize=12,
        textColor=colors.HexColor('#082A4D'),
        spaceBefore=12,
        spaceAfter=6
    )

    elementos = []

    header = Table([
        [
            Paragraph("<b>CRV</b><br/><font size='7'>CONSTRUCCIONES Y<br/>URBANIZACIONES</font>", normal_center),
            Paragraph(
                "<b>EXTRACTO FINANCIERO DEL CRÉDITO</b><br/>"
                "<font size='8'>CONSTRUCCIONES Y URBANIZACIONES S.A.S<br/>"
                "NIT: 901.527.083-2 - IBAGUÉ, TOLIMA</font>",
                titulo_style
            ),
            Paragraph(
                f"<b>Fecha:</b> {date.today().strftime('%d/%m/%Y')}<br/>"
                f"<b>Pagaré:</b> {getattr(credito, 'numero_pagare', None) or getattr(credito, 'pagare', '')}<br/>"
                f"<b>Estado:</b> {estado_credito}",
                styles['BodyText']
            )
        ]
    ], colWidths=[3.2*cm, 10.5*cm, 5.5*cm])

    header.setStyle(TableStyle([
        ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#E5E7EB')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('BACKGROUND', (0, 0), (-1, -1), colors.white),
        ('TOPPADDING', (0, 0), (-1, -1), 12),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 12),
    ]))

    elementos.append(header)
    elementos.append(Spacer(1, 10))

    datos_cliente = Table([
        ['CLIENTE', credito.cliente, 'CÉDULA', getattr(credito, 'cedula_cliente', '')],
        ['MONTO CRÉDITO', money(getattr(credito, 'monto', 0)), 'INTERÉS', f"{credito.interes}%"],
        ['FECHA CRÉDITO', fecha(getattr(credito, 'fecha_creacion', None)), 'DEUDA A LA FECHA', money(deuda_total)]
    ], colWidths=[3.5*cm, 6.7*cm, 3.5*cm, 5.5*cm])

    datos_cliente.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#082A4D')),
        ('BACKGROUND', (2, 0), (2, -1), colors.HexColor('#082A4D')),
        ('TEXTCOLOR', (0, 0), (0, -1), colors.white),
        ('TEXTCOLOR', (2, 0), (2, -1), colors.white),
        ('BACKGROUND', (1, 0), (1, -1), colors.HexColor('#F8FAFC')),
        ('BACKGROUND', (3, 0), (3, -1), colors.HexColor('#F8FAFC')),
        ('FONTNAME', (0, 0), (-1, -1), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#CBD5E1')),
        ('TOPPADDING', (0, 0), (-1, -1), 7),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
    ]))

    elementos.append(datos_cliente)
    elementos.append(Spacer(1, 12))

    resumen = Table([
        ['TOTAL PAGADO', 'CAPITAL PAGADO', 'INTERÉS PAGADO', 'MORA', 'ABONOS CAPITAL', 'INYECCIONES'],
        [
            money(total_pagado),
            money(total_capital),
            money(total_interes),
            money(mora_total),
            money(total_abonos + total_prepago),
            money(total_inyectado)
        ]
    ], colWidths=[3.2*cm] * 6)

    resumen.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#D4AF37')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('BACKGROUND', (0, 1), (0, 1), colors.HexColor('#EAF5FF')),
        ('BACKGROUND', (1, 1), (1, 1), colors.HexColor('#E8F5E9')),
        ('BACKGROUND', (2, 1), (2, 1), colors.HexColor('#F8FAFC')),
        ('BACKGROUND', (3, 1), (3, 1), colors.HexColor('#FDECEC')),
        ('BACKGROUND', (4, 1), (4, 1), colors.HexColor('#FFF7E6')),
        ('BACKGROUND', (5, 1), (5, 1), colors.HexColor('#EAF5FF')),
        ('FONTNAME', (0, 0), (-1, -1), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 7.5),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#E5E7EB')),
        ('INNERGRID', (0, 0), (-1, -1), 0.4, colors.white),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
    ]))

    elementos.append(resumen)

    elementos.append(Paragraph("Historial de pagos", seccion_style))

    pagos_data = [[
        'Fecha',
        'N° cuota',
        'Valor pagado',
        'Interés',
        'Capital',
        'Mora',
        'Prepago capital',
        'Medio',
        'Tipo'
    ]]

    for pago in pagos:
        cuota = cuotas_dict.get(pago.cuota_id)
        numero_cuota = cuota.numero if cuota else ''

        pagos_data.append([
            fecha(pago.fecha),
            numero_cuota,
            money(pago.valor),
            money(pago.valor_aplicado_interes),
            money(pago.valor_aplicado_capital),
            money(pago.valor_aplicado_mora),
            money(pago.valor_aplicado_prepago_capital),
            pago.medio_pago or '',
            pago.tipo_pago or 'PAGO'
        ])

    if len(pagos_data) == 1:
        pagos_data.append(['Sin pagos registrados', '', '', '', '', '', '', '', ''])

    tabla_pagos = Table(
        pagos_data,
        repeatRows=1,
        colWidths=[2.1*cm, 1.5*cm, 2.5*cm, 2.2*cm, 2.2*cm, 1.8*cm, 2.5*cm, 2.1*cm, 2.4*cm]
    )

    estilo_pagos = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#082A4D')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 6.8),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('GRID', (0, 0), (-1, -1), 0.35, colors.HexColor('#CBD5E1')),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
    ]

    for i in range(1, len(pagos_data)):
        color = colors.HexColor('#FFFFFF') if i % 2 else colors.HexColor('#F8FAFC')
        estilo_pagos.append(('BACKGROUND', (0, i), (-1, i), color))

    tabla_pagos.setStyle(TableStyle(estilo_pagos))
    elementos.append(tabla_pagos)

    elementos.append(Paragraph("Abonos a capital", seccion_style))

    abonos_data = [[
        'Fecha',
        'Valor abonado',
        'Medio de pago',
        'Observación'
    ]]

    for abono in abonos_capital:
        abonos_data.append([
            fecha(abono.fecha),
            money(abono.valor),
            abono.medio_pago or '',
            abono.observacion or 'Abono a capital'
        ])

    if len(abonos_data) == 1:
        abonos_data.append(['Sin abonos a capital registrados', '', '', ''])

    tabla_abonos = Table(
        abonos_data,
        repeatRows=1,
        colWidths=[3*cm, 4*cm, 4*cm, 8.2*cm]
    )

    estilo_abonos = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#082A4D')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 7.5),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('GRID', (0, 0), (-1, -1), 0.35, colors.HexColor('#CBD5E1')),
        ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#E8F5E9')),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]

    tabla_abonos.setStyle(TableStyle(estilo_abonos))
    elementos.append(tabla_abonos)

    elementos.append(Paragraph("Inyecciones de capital", seccion_style))

    iny_data = [[
        'Fecha',
        'N° cuota',
        'Valor inyectado',
        'Observación'
    ]]

    for iny in inyecciones:
        iny_data.append([
            fecha(iny.fecha),
            iny.numero_cuota,
            money(iny.valor),
            iny.observacion or ''
        ])

    if len(iny_data) == 1:
        iny_data.append(['Sin inyecciones registradas', '', '', ''])

    tabla_iny = Table(
        iny_data,
        repeatRows=1,
        colWidths=[3*cm, 2.5*cm, 4*cm, 9.7*cm]
    )

    estilo_iny = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#082A4D')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 7.5),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('GRID', (0, 0), (-1, -1), 0.35, colors.HexColor('#CBD5E1')),
        ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#FFF7E6')),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]

    tabla_iny.setStyle(TableStyle(estilo_iny))
    elementos.append(tabla_iny)

    elementos.append(Spacer(1, 12))

    nota = Paragraph(
        "<font size='8' color='#475569'>"
        "Este extracto fue generado automáticamente con base en los pagos, abonos, inyecciones de capital y movimientos registrados en el sistema financiero."
        "</font>",
        styles['BodyText']
    )

    elementos.append(nota)

    doc.build(elementos)
    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=False,
        download_name=f"extracto_credito_{credito.id}.pdf",
        mimetype='application/pdf'
    )

@app.route('/recibo_pago/<int:pago_id>')
def recibo_pago_pdf(pago_id):
    if 'user' not in session:
        return redirect('/login')

    pago = Pago.query.get_or_404(pago_id)
    cuota = Cuota.query.get_or_404(pago.cuota_id)
    credito = Credito.query.get_or_404(cuota.credito_id)

    buffer = BytesIO()
    from reportlab.pdfgen import canvas
    pdf = canvas.Canvas(buffer, pagesize=letter)

    width, height = letter  # 612 x 792
    centro_x = width / 2    # 306

    gris = colors.HexColor('#e6e6e6')

    def caja(x, y, w, h, texto=None, fill_color=None, bold=False, center=False, font_size=10):
        pdf.setStrokeColor(colors.black)
        pdf.setLineWidth(0.8)

        if fill_color:
            pdf.setFillColor(fill_color)
            pdf.rect(x, y, w, h, fill=1, stroke=1)
        else:
            pdf.setFillColor(colors.white)
            pdf.rect(x, y, w, h, fill=1, stroke=1)

        pdf.setFillColor(colors.black)

        if texto is not None:
            texto = str(texto).strip()
            fuente = "Helvetica-Bold" if bold else "Helvetica"
            tam = font_size

            while tam > 6 and stringWidth(texto, fuente, tam) > (w - 8):
                tam -= 0.5

            pdf.setFont(fuente, tam)

            if center:
                pdf.drawCentredString(x + (w / 2), y + (h / 2) - (tam / 3), texto)
            else:
                pdf.drawString(x + 4, y + (h / 2) - (tam / 3), texto)

    # =========================
    # ENCABEZADO SUPERIOR
    # =========================
    logo_path = os.path.join(app.static_folder, 'logo.png')
    if os.path.exists(logo_path):
        pdf.drawImage(ImageReader(logo_path), 70, 650, width=105, height=70, mask='auto')

    pdf.setFillColor(colors.black)
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawCentredString(centro_x, 705, "CONSTRUCCIONES Y URBANIZACIONES S.A.S")
    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawCentredString(centro_x, 691, "NIT: 901.527.083-2")
    pdf.drawCentredString(centro_x, 677, "AV. AMBALÁ N° 27-136 - PISO 3")
    pdf.drawCentredString(centro_x, 663, "IBAGUÉ - TOLIMA")
    pdf.drawCentredString(centro_x, 649, "TELÉFONO: 311 414 5843")

    # =========================
    # BLOQUES SUPERIORES
    # =========================
    # Todo el bloque útil se centra visualmente entre x=55 y x=557
    # ancho total aprox = 502 pt

    # Cliente
    x1 = 55
    y1 = 555
    label_w = 95
    value_w = 205
    row_h = 26

    datos_cliente = [
        ("RECIBIDO DE", credito.cliente),
        ("DOCUMENTO", credito.cedula_cliente or ""),
        ("DIRECCIÓN", credito.direccion_cliente or ""),
        ("TELÉFONO", credito.telefono_1 or credito.telefono_2 or ""),
        ("CIUDAD", credito.sede or "IBAGUÉ"),
    ]

    y = y1
    for etiqueta, valor in datos_cliente:
        caja(x1, y, label_w, row_h, etiqueta, gris, bold=True, center=True, font_size=8)
        caja(x1 + label_w, y, value_w, row_h, valor, None, bold=False, center=False, font_size=9)
        y -= row_h

    # Fecha y forma de pago
    xr = 355
    caja(xr, 555, 115, 26, "FECHA DE RECIBO", gris, bold=True, center=True, font_size=8)
    caja(xr + 115, 555, 125, 26, fecha_recibo_es(pago.fecha), None, center=True, font_size=9)

    caja(xr, 503, 115, 28, "FORMA DE PAGO", gris, bold=True, center=True, font_size=8)
    caja(xr + 115, 503, 125, 28, pago.medio_pago.upper(), None, center=True, font_size=9)

    entidad_pago = pago.medio_pago.upper()
    if entidad_pago == "EFECTIVO":
        entidad_pago = "CAJA"

    caja(xr, 471, 115, 28, "ENTIDAD DE PAGO", gris, bold=True, center=True, font_size=8)
    caja(xr + 115, 471, 125, 28, entidad_pago, None, center=True, font_size=9)

    # =========================
    # TABLA CENTRAL
    # =========================
    tabla_x = 55
    tabla_y = 340

    caja(tabla_x, tabla_y + 66, 32, 18, "CANT", gris, bold=True, center=True, font_size=8)
    caja(tabla_x + 32, tabla_y + 66, 270, 18, "DESCRIPCIÓN", gris, bold=True, center=True, font_size=8)
    caja(tabla_x + 302, tabla_y + 66, 140, 18, "PAGO", gris, bold=True, center=True, font_size=8)

    descripcion = f"PAGO CUOTA N° {cuota.numero} DE {credito.cuotas} MES: {MESES_ES[cuota.fecha_pago.month]}"

    caja(tabla_x, tabla_y + 33, 32, 33, "1", None, center=True, font_size=10)
    caja(tabla_x + 32, tabla_y + 33, 220, 33, descripcion, None, bold=True, center=True, font_size=9)
    caja(tabla_x + 252, tabla_y + 33, 50, 33, "VALOR", None, bold=True, center=True, font_size=8)
    caja(tabla_x + 302, tabla_y + 33, 140, 33, formato_cop(cuota.valor_cuota), None, bold=True, center=True, font_size=10)

    # =========================
    # RESUMEN
    # =========================
    valor_mora = round(pago.valor_aplicado_mora or 0, 2)
    valor_cuota = round(cuota.valor_cuota or 0, 2)
    valor_exigible = round(valor_cuota + valor_mora, 2)
    valor_pagado = round(pago.valor or 0, 2)
    saldo_pendiente_cuota = round(max(valor_exigible - valor_pagado, 0), 2)

    res_label_x = 335
    res_box_x = 345
    res_box_w = 97

    pdf.setFont("Helvetica-Bold", 10)
    pdf.setFillColor(colors.black)

    pdf.drawRightString(res_label_x, tabla_y + 10, "INTERESES")
    pdf.setFillColor(colors.red)
    pdf.drawRightString(res_box_x + res_box_w - 8, tabla_y + 10, formato_cop(valor_mora))

    pdf.setFillColor(colors.black)
    pdf.drawRightString(res_label_x, tabla_y - 18, "VALOR EXIGIBLE")
    caja(res_box_x, tabla_y - 30, res_box_w, 24, formato_cop(valor_exigible), None, bold=True, center=True, font_size=10)

    pdf.drawRightString(res_label_x, tabla_y - 48, "TOTAL PAGADO")
    caja(res_box_x, tabla_y - 60, res_box_w, 24, formato_cop(valor_pagado), None, bold=True, center=True, font_size=10)

    if saldo_pendiente_cuota > 0:
        pdf.drawRightString(res_label_x, tabla_y - 78, "SALDO PENDIENTE CUOTA")
        caja(res_box_x, tabla_y - 90, res_box_w, 24, formato_cop(saldo_pendiente_cuota), None, bold=True, center=True, font_size=10)
        base_y = 70
    else:
        base_y = 100

    # =========================
    # BLOQUE INFERIOR
    # =========================
    caja(55, base_y + 28, 120, 40, "VALOR RECIBIDO EN LETRA", gris, bold=True, center=True, font_size=8)
    caja(175, base_y + 28, 310, 40, numero_a_letras(valor_pagado), None, center=True, font_size=10)

    observacion = pago.observacion or f"PAGO REGISTRADO EL {fecha_recibo_es(pago.fecha)}"
    caja(55, base_y - 12, 120, 40, "OBSERVACIÓN", gris, bold=True, center=True, font_size=8)
    caja(175, base_y - 12, 310, 40, observacion, None, center=False, font_size=9)

    pdf.showPage()
    pdf.save()
    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name=f"recibo_pago_{pago.id}.pdf",
        mimetype="application/pdf"
    )

@app.route('/detalle_pago/<int:pago_id>')
def detalle_pago(pago_id):
    if 'user' not in session:
        return redirect('/login')

    pago = Pago.query.get_or_404(pago_id)
    cuota = Cuota.query.get_or_404(pago.cuota_id)
    credito = Credito.query.get_or_404(cuota.credito_id)

    return render_template(
        'detalle_pago.html',
        pago=pago,
        cuota=cuota,
        credito=credito
    )

@app.route('/detalle_pago_pdf/<int:pago_id>')
def detalle_pago_pdf(pago_id):
    if 'user' not in session:
        return redirect('/login')

    pago = Pago.query.get_or_404(pago_id)
    cuota = Cuota.query.get_or_404(pago.cuota_id)
    credito = Credito.query.get_or_404(cuota.credito_id)

    buffer = BytesIO()
    from reportlab.pdfgen import canvas
    pdf = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter

    pdf.setFillColor(colors.white)
    pdf.rect(0, 0, width, height, fill=1, stroke=0)

    # Logo
    logo_path = os.path.join(app.static_folder, 'logo.png')
    if os.path.exists(logo_path):
        pdf.drawImage(ImageReader(logo_path), 40, 705, width=90, height=55, mask='auto')

    # Encabezado empresa
    pdf.setFillColor(colors.black)
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawCentredString(320, 745, "CONSTRUCCIONES Y URBANIZACIONES S.A.S")
    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawCentredString(320, 730, "NIT: 901.527.083-2")
    pdf.drawCentredString(320, 715, "AV. AMBALÁ N° 27-136 - PISO 3")
    pdf.drawCentredString(320, 700, "IBAGUÉ - TOLIMA")
    pdf.drawCentredString(320, 685, "TELÉFONO: 311 414 5843")

    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawString(40, 645, "DETALLE DEL PAGO")

    pdf.setFont("Helvetica", 11)
    y = 615
    salto = 20

    datos = [
        ("Cliente", credito.cliente),
        ("Pagaré", credito.numero_pagare),
        ("Cuota", cuota.numero),
        ("Fecha del pago", pago.fecha.strftime('%d/%m/%Y') if pago.fecha else ''),
        ("Medio de pago", pago.medio_pago or ''),
        ("Tipo de pago", pago.tipo_pago or 'No definido'),
        ("Valor pagado", formato_cop(pago.valor)),
        ("Saldo pendiente antes del pago", formato_cop(pago.saldo_pendiente_antes_pago)),
        ("Total exigible al pago", formato_cop(pago.total_exigible_al_pago)),
        ("Días de mora al pago", pago.dias_mora_pagados if pago.dias_mora_pagados is not None else 0),
        ("Mora generada al pago", formato_cop(pago.mora_generada_al_pago)),
        ("Aplicado a interés", formato_cop(pago.valor_aplicado_interes)),
        ("Aplicado a capital", formato_cop(pago.valor_aplicado_capital)),
        ("Aplicado a mora", formato_cop(pago.valor_aplicado_mora)),
        ("Prepago a capital", formato_cop(pago.valor_aplicado_prepago_capital)),
    ]

    for etiqueta, valor in datos:
        pdf.setFont("Helvetica-Bold", 11)
        pdf.drawString(40, y, f"{etiqueta}:")
        pdf.setFont("Helvetica", 11)
        pdf.drawString(220, y, str(valor))
        y -= salto

        if y < 100:
            pdf.showPage()
            y = 750

    if pago.observacion:
        y -= 10
        pdf.setFont("Helvetica-Bold", 11)
        pdf.drawString(40, y, "Observación:")
        y -= 18
        pdf.setFont("Helvetica", 11)
        pdf.drawString(40, y, str(pago.observacion))

    pdf.showPage()
    pdf.save()
    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name=f"detalle_pago_{pago.id}.pdf",
        mimetype="application/pdf"
    )

@app.route('/eliminar_credito/<int:credito_id>', methods=['POST'])
def eliminar_credito(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)
    sede = credito.sede
    origen = request.form.get('origen', 'activos')

    # Borrar abonos a capital del crédito
    AbonoCapital.query.filter_by(credito_id=credito.id).delete()

    # Borrar inyecciones de capital del crédito
    InyeccionCapital.query.filter_by(credito_id=credito.id).delete()

    # Borrar cambios de tasa del crédito
    CambioTasaInteresCredito.query.filter_by(credito_id=credito.id).delete()

    # Borrar pagos y cuotas manualmente para evitar residuos
    cuotas = Cuota.query.filter_by(credito_id=credito.id).all()

    for cuota in cuotas:
        Pago.query.filter_by(cuota_id=cuota.id).delete()

    Cuota.query.filter_by(credito_id=credito.id).delete()
    try:
        db.session.delete(credito)
        db.session.commit()
        flash('Crédito eliminado correctamente.', 'success')

    except Exception as e:
        db.session.rollback()
        flash(f'Error al eliminar crédito: {str(e)}', 'error')

    if origen == 'cancelados':
        return redirect(url_for('ver_creditos_cancelados', sede=sede))

    return redirect(url_for('ver_creditos', sede=sede))

@app.route('/paz_y_salvo')
def paz_y_salvo():
    if 'user' not in session:
        return redirect('/login')

    q = request.args.get('q', '').strip()
    usuario = Usuario.query.filter_by(username=session['user']).first()

    if  usuario.rol=='admin':
        creditos = Credito.query.order_by(Credito.fecha_creacion.desc()).all()
    else:
        creditos = Credito.query.filter(db.func.lower(Credito.sede) == usuario.username.lower()).order_by(Credito.fecha_creacion.desc()).all()


    resultados = []
    for credito in creditos:
        if not credito_esta_cancelado(credito):
            continue

        texto_busqueda = " ".join([
            str(credito.cliente or ''),
            str(credito.cedula_cliente or ''),
            str(credito.numero_pagare or ''),
            str(credito.sede or '')
        ]).lower()

        if q and q.lower() not in texto_busqueda:
            continue

        resultados.append(credito)

    return render_template(
        'paz_y_salvo.html',
        creditos=resultados,
        q=q
    )


def enviar_paz_y_salvo_por_correo(credito_id):
    ruta_archivo = None
    try:
        credito = Credito.query.get_or_404(credito_id)
        db.session.refresh(credito)

        correo_cliente = getattr(credito, 'correo_cliente', None)
        if not correo_cliente or correo_cliente == 'No registrado':
            return {
                "exito": False, 
                "mensaje": "Crédito en 0, pero el cliente no cuenta con correo para enviar Paz y Salvo."
            }

        nombre_cliente = getattr(credito, 'cliente', 'Cliente')

        fecha_hoy = date.today()

        ultimo_pago = db.session.query(Pago).join(
                Cuota, Pago.cuota_id == Cuota.id
            ).filter(
                Cuota.credito_id == credito.id,
                Pago.tipo_pago != 'ABONO_CAPITAL',
                Pago.activo == True
            ).order_by(Pago.fecha.desc()).first()
        
            
        if ultimo_pago and ultimo_pago.fecha:
            fecha_cancelacion = ultimo_pago.fecha.date() if hasattr(ultimo_pago.fecha, 'date') else ultimo_pago.fecha
        else:
            fecha_cancelacion = fecha_hoy

        fecha_credito = credito.fecha_creacion.date() if credito.fecha_creacion else fecha_hoy

        monto_letras = numero_a_letras(credito.monto_financiado or 0)
        monto_numero = formato_cop(credito.monto_financiado or 0)

        fecha_actual = fecha_documento_es(fecha_hoy)
        fecha_credito_larga = fecha_documento_es(fecha_credito)

        fecha_cancelacion = fecha_documento_es(fecha_cancelacion)

        html_paz = render_template(
            'paz_y_salvo_documento.html', 
            credito=credito,
            fecha_actual=fecha_actual,
            fecha_cancelacion=fecha_cancelacion,
            fecha_credito_larga=fecha_credito_larga,
            monto_letras=monto_letras,
            monto_numero=monto_numero,
            es_correo=True
        )

        ruta_static_abs = os.path.abspath('static')
        html_final = html_paz.replace('src="/static/', f'src="file:///{ruta_static_abs}/')
        html_final = html_final.replace('src="static/', f'src="file:///{ruta_static_abs}/')

        os.makedirs('static', exist_ok=True)
        nombre_archivo = f"Paz_Y_Salvo_{credito_id}_{datetime.now().strftime('%Y%m%d%H%M%S')}.png"
        ruta_archivo = os.path.join('static', nombre_archivo)

        hti = get_html2image_instance()
        if not hti:
            return {"exito": False, "mensaje": "No se pudo iniciar el generador de imágenes."}

        hti.screenshot(
            html_str=html_final,
            save_as=nombre_archivo,
            size=(1050, 1360)  # Proporción de hoja carta para imagen
        )

        if not os.path.exists(ruta_archivo):
            return {"exito": False, "mensaje": "No se pudo generar la imagen del Paz y Salvo."}

        configuration = Configuration()
        configuration.api_key['api-key'] = current_app.config.get('BREVO_API_KEY')
        api_instance = TransactionalEmailsApi(ApiClient(configuration))

        msg = SendSmtpEmail(
            to=[{"email": correo_cliente, "name": nombre_cliente}],
            cc=[{"email": "carteraconstructoracrv@hotmail.com", "name": "Cartera_CRV"}],
            reply_to={"email": "carteraconstructoracrv@hotmail.com"},
            subject=f"CERTIFICADO DE PAZ Y SALVO - Crédito N° {credito.numero_pagare or credito.id}",
            html_content=render_template(
                'correo_paz_y_salvo.html',
                nombre_cliente=nombre_cliente,
                credito=credito
            ),
            sender={
                "name": "Financiera CRV", 
                "email": current_app.config.get('MAIL_DEFAULT_SENDER') or os.environ.get('MAIL_DEFAULT_SENDER')
            },
            attachment=[
                SendSmtpEmailAttachment(
                    content=base64.b64encode(open(ruta_archivo, 'rb').read()).decode('utf-8'),
                    name=nombre_archivo
                )
            ]
        )
        
        api_instance.send_transac_email(msg)
        return {
            "exito": True, 
            "mensaje": f"¡Crédito cancelado en total! Paz y Salvo (imagen) enviado al correo {correo_cliente}."
        }

    except Exception as e:
        print(f"ERROR AL ENVIAR PAZ Y SALVO: {str(e)}")
        traceback.print_exc()
        return {"exito": False, "mensaje": f"Error al enviar paz y salvo: {str(e)}"}
    finally:
        if ruta_archivo and os.path.exists(ruta_archivo):
            os.remove(ruta_archivo)


@app.route('/pagare_credito/<int:credito_id>')
def pagare_credito(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)

    fecha_suscripcion = obtener_fecha_credito_real(credito)
    fecha_inicial_pagos, fecha_vencimiento_final, dia_pago = obtener_primera_y_ultima_cuota(credito)

    valor_pagare = (credito.monto or 0) - (credito.abono_inicial or 0)
    valor_pagare_letras = numero_a_letras_es(valor_pagare)

    contexto = {
        'credito': credito,
        'lugar_suscripcion': 'Ibagué, Tolima',
        'fecha_suscripcion': fecha_suscripcion,
        'fecha_suscripcion_texto': fecha_a_ddmmyyyy(fecha_suscripcion),
        'valor_pagare': valor_pagare,
        'valor_pagare_letras': valor_pagare_letras,
        'plazo_meses': credito.cuotas,
        'dia_pago': dia_pago,
        'fecha_inicial_pagos': fecha_inicial_pagos,
        'fecha_vencimiento_final': fecha_vencimiento_final,
        'fecha_inicial_pagos_texto': fecha_a_ddmmyyyy(fecha_inicial_pagos),
        'fecha_vencimiento_final_texto': fecha_a_ddmmyyyy(fecha_vencimiento_final),
        'fecha_carta_texto': formatear_fecha_larga(fecha_suscripcion),
        'cuota_mensual': credito.cuota_mensual or 0,
        'interes_mensual': credito.interes or 0,
        'desde_creacion': request.args.get('desde') == 'crear',
        'volver_url': url_for('dashboard') if request.args.get('desde') == 'crear'
                    else url_for('ver_cuotas', credito_id=credito.id)
    }

    return render_template('pagare_credito.html', **contexto)

def credito_esta_cancelado(credito):
    cuotas = Cuota.query.filter_by(credito_id=credito.id).all()

    if not cuotas:
        return False

    return all(c.estado in ['PAGADA', 'LIQUIDADA'] for c in cuotas)

@app.route('/generar_paz_y_salvo/<int:credito_id>')
def generar_paz_y_salvo(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)

    if not credito_esta_cancelado(credito):
        return "Este crédito aún no está cancelado o liquidado."

    fecha_hoy = date.today()
    
    ultimo_pago = db.session.query(Pago).join(
        Cuota, Pago.cuota_id == Cuota.id
    ).filter(
        Cuota.credito_id == credito.id,
        Pago.tipo_pago != 'ABONO_CAPITAL',
        Pago.activo == True
    ).order_by(Pago.fecha.desc()).first()

    
    if ultimo_pago and ultimo_pago.fecha:
        fecha_cancelacion = ultimo_pago.fecha.date() if hasattr(ultimo_pago.fecha, 'date') else ultimo_pago.fecha
    else:
        fecha_cancelacion = fecha_hoy

    fecha_credito = credito.fecha_creacion.date() if credito.fecha_creacion else fecha_hoy

    total_inyecciones = sum(i.valor for i in credito.inyecciones_capital) if credito.inyecciones_capital else 0  
        
    monto_numero = formato_cop((credito.monto_financiado or 0) + total_inyecciones)
    monto_letras = numero_a_letras((credito.monto_financiado or 0) + total_inyecciones)

    fecha_actual = fecha_documento_es(fecha_hoy)
    fecha_cancelacion= fecha_documento_es(fecha_cancelacion)
    fecha_credito_larga = fecha_documento_es(fecha_credito)
                               
    return render_template(
        'paz_y_salvo_documento.html',
        credito=credito,
        fecha_actual=fecha_actual,
        fecha_cancelacion=fecha_cancelacion,
        fecha_credito_larga=fecha_credito_larga,
        monto_letras=monto_letras,
        monto_numero=monto_numero
    )

@app.route('/plan_pagos/<int:credito_id>')
def plan_pagos_credito(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)
    cuotas = Cuota.query.filter_by(credito_id=credito.id).order_by(Cuota.numero.asc()).all()

    primera_cuota = cuotas[0] if cuotas else None
    ultima_cuota = cuotas[-1] if cuotas else None

    total_inyecciones = sum(i.valor for i in credito.inyecciones_capital) if credito.inyecciones_capital else 0

    valor_total = (credito.monto_financiado or 0) + total_inyecciones

    valor_solicitado= valor_total + credito.abono_inicial

    cuota_mensual = ultima_cuota.valor_cuota if ultima_cuota else 0
    cuota_activa = next((c for c in cuotas if c.estado != 'PAGADA'), None)
    
    if cuota_activa:
        saldo_actual = cuota_activa.saldo_inicial or 0
    else:
        
        saldo_actual = 0

    fecha_credito = credito.fecha_creacion.date() if credito.fecha_creacion else date.today()

    return render_template(
        'plan_pagos.html',
        credito=credito,
        cuotas=cuotas,
        valor_total=valor_total,
        valor_solicitado=valor_solicitado,
        saldo_actual=saldo_actual,
        cuota_mensual=cuota_mensual,
        fecha_credito=fecha_credito.strftime('%d/%m/%Y')
    )

@app.route('/agregar_sede', methods=['GET', 'POST'])
def agregar_sede():
    if 'user' not in session:
        return redirect('/login')

    if request.method == 'POST':
        nombre = request.form.get('nombre', '').strip().upper()

        if not nombre:
            flash('Debes ingresar el nombre de la sede.', 'error')
            return render_template('agregar_sede.html')

        existente = Sede.query.filter_by(nombre=nombre).first()
        if existente:
            flash('Esa sede ya existe.', 'error')
            return render_template('agregar_sede.html')

        try:
            nueva_sede = Sede(nombre=nombre, activa=True)
            db.session.add(nueva_sede)
            db.session.commit()
            flash('Sede agregada correctamente.', 'success')
            return redirect('/dashboard')
        except Exception as e:
            db.session.rollback()
            flash(f'Error al agregar sede: {str(e)}', 'error')

    return render_template('agregar_sede.html')

@app.route('/inyeccion_capital/<int:credito_id>', methods=['GET', 'POST'])
def inyeccion_capital(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)

    tipo_cuota_upper = str(credito.tipo_cuota).upper().strip()
    if tipo_cuota_upper not in ['VARIABLE', 'FIJA', 'FIJO']:
        flash("Este crédito no es de cuota variable ni fija.", "error")
        return redirect(url_for('ver_cuotas', credito_id=credito.id))

    if not credito.permite_inyeccion_capital:
        flash("Este crédito no permite inyección de capital.", "error")
        return redirect(url_for('ver_cuotas', credito_id=credito.id))

    if request.method == 'POST':
        numero_cuota = int(request.form['numero_cuota'])
        fecha = datetime.strptime(request.form['fecha'], '%Y-%m-%d')
        valor = limpiar_valor_moneda(request.form['valor'])
        observacion = request.form.get('observacion', '').strip()

        cuotas_futuras_ids = [
            c.id for c in Cuota.query.filter(
                Cuota.credito_id == credito.id,
                Cuota.numero >= numero_cuota
            ).all()
        ]

        if cuotas_futuras_ids:
            pagos_futuros = Pago.query.filter(Pago.cuota_id.in_(cuotas_futuras_ids)).count()

            if pagos_futuros > 0:
                flash(
                    "No se puede aplicar esta inyección porque existen pagos registrados "
                    "en la cuota seleccionada o en cuotas posteriores.",
                    "error"
                )
                return redirect(url_for('ver_cuotas', credito_id=credito.id))

        nueva = InyeccionCapital(
            credito_id=credito.id,
            numero_cuota=numero_cuota,
            fecha=fecha,
            valor=valor,
            observacion=observacion
        )

        db.session.add(nueva)
        db.session.flush()

        cuota_anterior = Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.numero < numero_cuota
        ).order_by(Cuota.numero.desc()).first()

        if cuota_anterior:
            saldo = cuota_anterior.saldo_restante
        else:
            saldo = credito.monto_financiado

        # Cálculo de la nueva cuota fija uniforme para el resto del plazo si el crédito es fijo
        nuevo_valor_cuota_fija = 0
        if tipo_cuota_upper in ['FIJA', 'FIJO']:
            cuotas_restantes_total = credito.cuotas - numero_cuota + 1
            tasa_decimal = (credito.interes or 0) / 100

            inyecciones_iniciales = InyeccionCapital.query.filter_by(
                credito_id=credito.id,
                numero_cuota=numero_cuota
            ).all()
            adicion_inicial = sum(i.valor or 0 for i in inyecciones_iniciales)
            saldo_base_fija = round(saldo + adicion_inicial, 2)

            if tasa_decimal > 0:
                n = cuotas_restantes_total
                i_tasa = tasa_decimal
                nuevo_valor_cuota_fija = round(
                    saldo_base_fija * (i_tasa * (1 + i_tasa)**n) / ((1 + i_tasa)**n - 1),
                    2
                )
            else:
                nuevo_valor_cuota_fija = round(saldo_base_fija / max(cuotas_restantes_total, 1), 2)

        # Borrar solo cuotas desde la inyección hacia adelante
        Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.numero >= numero_cuota
        ).delete()
        db.session.commit()

        dia_original = credito.fecha_creacion.day

        for numero in range(numero_cuota, credito.cuotas + 1):
            fecha_pago = sumar_meses(
                credito.fecha_creacion,
                numero - 1,
                dia_fijo=dia_original
            )

            tasa_mes = obtener_tasa_interes_variable(
                fecha_pago.year,
                credito.interes
            )

            inyecciones = InyeccionCapital.query.filter_by(
                credito_id=credito.id,
                numero_cuota=numero
            ).all()

            adicion_capital = round(sum(i.valor or 0 for i in inyecciones), 2)

            saldo_inicial = round(saldo + adicion_capital, 2)
            interes_mes = round(saldo_inicial * (tasa_mes / 100), 2)

            if tipo_cuota_upper in ['FIJA', 'FIJO']:
                # Mantiene el valor fijo unificado idéntico para todas las cuotas restantes desde la inyección
                valor_cuota = nuevo_valor_cuota_fija
                capital = round(valor_cuota - interes_mes, 2)
                saldo = round(saldo_inicial - capital, 2)
            else:
                cuotas_restantes = credito.cuotas - numero + 1
                capital = round(saldo_inicial / max(cuotas_restantes, 1), 2)
                valor_cuota = round(capital + interes_mes, 2)
                saldo = round(saldo_inicial - capital, 2)

            if saldo < 0:
                capital = round(capital + saldo, 2)
                saldo = 0

            nueva_cuota = Cuota(
                credito_id=credito.id,
                numero=numero,
                fecha_pago=fecha_pago,
                valor_cuota=valor_cuota,
                saldo_inicial=saldo_inicial,
                capital=capital,
                interes=interes_mes,
                saldo_restante=saldo,
                saldo_pendiente=valor_cuota,
                tasa_mora_mensual_cuota=0,
                porcentaje_mora_aplicado=0,
                dias_mora=0,
                interes_mora=0,
                total_cobro=valor_cuota,
                estado='PENDIENTE'
            )

            db.session.add(nueva_cuota)

        db.session.commit()

        return redirect(url_for(
            'ver_recibo_inyeccion_capital',
            inyeccion_id=nueva.id
        ))

    inyecciones = InyeccionCapital.query.filter_by(
        credito_id=credito.id
    ).order_by(InyeccionCapital.numero_cuota.asc()).all()

    return render_template(
        'inyeccion_capital.html',
        credito=credito,
        inyecciones=inyecciones
    )

@app.route('/simular_inyeccion/<int:credito_id>', methods=['GET', 'POST'])
def simular_inyeccion(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)

    cuotas = Cuota.query.filter_by(credito_id=credito.id).order_by(Cuota.numero.asc()).all()
    
    # Identificar la cuota activa (primera no pagada) y extraer su saldo_inicial exacto
    cuota_referencia_saldo = next(
        (c for c in cuotas if c.estado != 'PAGADO' and round(c.saldo_pendiente or 0, 2) > 0),
        None
    )    
    saldo_actual_simular = cuota_referencia_saldo.saldo_inicial if cuota_referencia_saldo else 0

    total_inyecciones = sum(i.valor for i in credito.inyecciones_capital) if credito.inyecciones_capital else 0

    valor_total = (credito.monto_financiado or 0) + total_inyecciones

    cuotas_simuladas = []

    if request.method == 'POST':
        numero_cuota = int(request.form['numero_cuota'])
        fecha = datetime.strptime(request.form['fecha'], '%Y-%m-%d')
        valor = limpiar_valor_moneda(request.form['valor'])

        # Buscar saldo base
        cuota_anterior = Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.numero < numero_cuota
        ).order_by(Cuota.numero.desc()).first()

        if cuota_anterior:
            saldo = cuota_anterior.saldo_restante
        else:
            saldo = credito.monto_financiado

        dia_original = credito.fecha_creacion.day

        for numero in range(numero_cuota, credito.cuotas + 1):

            fecha_pago = sumar_meses(
                credito.fecha_creacion,
                numero - 1,
                dia_fijo=dia_original
            )

            tasa_mes = obtener_tasa_interes_variable(
                fecha_pago.year,
                credito.interes
            )

            # Inyección SOLO en la cuota elegida
            adicion_capital = valor if numero == numero_cuota else 0

            saldo_inicial = round(saldo + adicion_capital, 2)

            interes_mes = round(saldo_inicial * (tasa_mes / 100), 2)

            cuotas_restantes = credito.cuotas - numero + 1
            capital = round(saldo_inicial / max(cuotas_restantes, 1), 2)

            valor_cuota = round(capital + interes_mes, 2)

            saldo = round(saldo_inicial - capital, 2)

            cuotas_simuladas.append({
                'numero': numero,
                'fecha': fecha_pago,
                'saldo_inicial': saldo_inicial,
                'adicion': adicion_capital,
                'interes': interes_mes,
                'capital': capital,
                'cuota': valor_cuota,
                'saldo_final': saldo
            })

    return render_template(
        'simular_inyeccion.html',
        credito=credito,
        cuotas=cuotas_simuladas,
        valor_total=valor_total,
        saldo_actual=saldo_actual_simular
    )

@app.route('/cambiar_tasa_interes_credito/<int:credito_id>', methods=['GET', 'POST'])
def cambiar_tasa_interes_credito(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)

    if credito.tipo_cuota != 'VARIABLE' or credito.tipo_interes != 'VARIABLE':
        flash("Este crédito no permite cambio de tasa variable.", "error")
        return redirect(url_for('ver_cuotas', credito_id=credito.id))

    if request.method == 'POST':
        numero_cuota = int(request.form['numero_cuota'])
        fecha_cambio = datetime.strptime(request.form['fecha_cambio'], '%Y-%m-%d')
        tasa_nueva = float(request.form['tasa_nueva'])
        observacion = request.form.get('observacion', '').strip()

        cuotas_futuras_ids = [
            c.id for c in Cuota.query.filter(
                Cuota.credito_id == credito.id,
                Cuota.numero >= numero_cuota
            ).all()
        ]

        if cuotas_futuras_ids:
            pagos_futuros = Pago.query.filter(Pago.cuota_id.in_(cuotas_futuras_ids)).count()

            if pagos_futuros > 0:
                flash(
                    "No se puede cambiar la tasa porque existen pagos registrados "
                    "en la cuota seleccionada o en cuotas posteriores.",
                    "error"
                )
                return redirect(url_for('ver_cuotas', credito_id=credito.id))

        cuota_anterior = Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.numero < numero_cuota
        ).order_by(Cuota.numero.desc()).first()

        if cuota_anterior:
            saldo = cuota_anterior.saldo_restante
            tasa_anterior = cuota_anterior.interes / cuota_anterior.saldo_inicial * 100 if cuota_anterior.saldo_inicial else credito.interes
        else:
            saldo = credito.monto_financiado
            tasa_anterior = credito.interes

        cambio = CambioTasaInteresCredito(
            credito_id=credito.id,
            numero_cuota=numero_cuota,
            fecha_cambio=fecha_cambio,
            tasa_anterior=tasa_anterior,
            tasa_nueva=tasa_nueva,
            observacion=observacion
        )

        db.session.add(cambio)
        db.session.commit()

        Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.numero >= numero_cuota
        ).delete()
        db.session.commit()

        dia_original = credito.fecha_creacion.day

        for numero in range(numero_cuota, credito.cuotas + 1):
            fecha_pago = sumar_meses(
                credito.fecha_creacion,
                numero - 1,
                dia_fijo=dia_original
            )

            inyecciones = InyeccionCapital.query.filter_by(
                credito_id=credito.id,
                numero_cuota=numero
            ).all()

            adicion_capital = round(sum(i.valor or 0 for i in inyecciones), 2)

            saldo_inicial = round(saldo + adicion_capital, 2)
            interes_mes = round(saldo_inicial * (tasa_nueva / 100), 2)

            cuotas_restantes = credito.cuotas - numero + 1
            capital = round(saldo_inicial / max(cuotas_restantes, 1), 2)

            valor_cuota = round(capital + interes_mes, 2)
            saldo = round(saldo_inicial - capital, 2)

            if saldo < 0:
                capital = round(capital + saldo, 2)
                saldo = 0

            nueva_cuota = Cuota(
                credito_id=credito.id,
                numero=numero,
                fecha_pago=fecha_pago,
                valor_cuota=valor_cuota,
                saldo_inicial=saldo_inicial,
                capital=capital,
                interes=interes_mes,
                saldo_restante=saldo,
                saldo_pendiente=valor_cuota,
                tasa_mora_mensual_cuota=0,
                porcentaje_mora_aplicado=0,
                dias_mora=0,
                interes_mora=0,
                total_cobro=valor_cuota,
                estado='PENDIENTE'
            )

            db.session.add(nueva_cuota)

        credito.saldo_actual = saldo
        db.session.commit()

        flash("Tasa de interés cambiada correctamente.", "success")
        return redirect(url_for('ver_cuotas', credito_id=credito.id))

    historial = CambioTasaInteresCredito.query.filter_by(
        credito_id=credito.id
    ).order_by(CambioTasaInteresCredito.numero_cuota.asc()).all()

    return render_template(
        'cambiar_tasa_interes_credito.html',
        credito=credito,
        historial=historial
    )

@app.route('/reversar_pago/<int:pago_id>', methods=['POST'])
def reversar_pago(pago_id):
    if 'user' not in session:
        return redirect('/login')

    pago = Pago.query.get_or_404(pago_id)

    if pago.reversado:
        return redirect(request.referrer or '/dashboard')

    cuota = Cuota.query.get_or_404(pago.cuota_id)
    credito = Credito.query.get_or_404(cuota.credito_id)

    motivo = request.form.get('motivo_reversion', '').strip()

    if not motivo:
        flash("Debes escribir el motivo de la reversión.", "error")
        return redirect(url_for('ver_cuotas', credito_id=credito.id))

    # Marcar pago como reversado, NO borrarlo
    pago.activo = False
    pago.reversado = True
    pago.motivo_reversion = motivo
    pago.fecha_reversion = datetime.now()

    db.session.flush()

    # Recalcular desde la cuota ANTERIOR para reconstruir la tabla
    numero_base = max((cuota.numero or 1) - 1, 0)

    cuota_base = Cuota.query.filter(
        Cuota.credito_id == credito.id,
        Cuota.numero == numero_base
    ).first()

    if cuota_base:
        fecha_base = (
            cuota_base.fecha_pago.date()
            if isinstance(cuota_base.fecha_pago, datetime)
            else cuota_base.fecha_pago
        )
    else:
        fecha_base = (
            credito.fecha_creacion.date()
            if isinstance(credito.fecha_creacion, datetime)
            else credito.fecha_creacion
        )

    if credito.tipo_cuota == 'VARIABLE' and credito.tipo_interes == 'VARIABLE':
        recalcular_cuotas_variables_pendientes(
            credito=credito,
            cuota_actual_numero=numero_base,
            fecha_base=fecha_base
        )
    else:
        recalcular_cuotas_pendientes(
            credito=credito,
            cuota_actual_numero=numero_base,
            fecha_base=fecha_base
        )

    db.session.commit()

    actualizar_mora_credito(credito, date.today())
    db.session.commit()

    flash("Pago reversado correctamente.", "success")
    return redirect(url_for('ver_cuotas', credito_id=credito.id))

@app.route('/historial_reversiones/<int:credito_id>')
def historial_reversiones(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)

    pagos_reversados = (
        db.session.query(Pago, Cuota)
        .join(Cuota, Pago.cuota_id == Cuota.id)
        .filter(
            Cuota.credito_id == credito.id,
            Pago.reversado == True
        )
        .order_by(Pago.fecha_reversion.desc())
        .all()
    )

    abonos_reversados = AbonoCapital.query.filter_by(
        credito_id=credito.id,
        reversado=True
    ).order_by(AbonoCapital.fecha_reversion.desc()).all()

    return render_template(
        'historial_reversiones.html',
        credito=credito,
        pagos_reversados=pagos_reversados,
        abonos_reversados=abonos_reversados
    )
    
@app.route('/fix_db')
def fix_db():
    try:
        from sqlalchemy import text

        db.session.execute(text("ALTER TABLE pago ADD COLUMN IF NOT EXISTS activo BOOLEAN DEFAULT TRUE"))
        db.session.execute(text("ALTER TABLE pago ADD COLUMN IF NOT EXISTS reversado BOOLEAN DEFAULT FALSE"))
        db.session.execute(text("ALTER TABLE pago ADD COLUMN IF NOT EXISTS motivo_reversion VARCHAR(255)"))
        db.session.execute(text("ALTER TABLE pago ADD COLUMN IF NOT EXISTS fecha_reversion TIMESTAMP"))

        db.session.commit()
        return "Columnas creadas correctamente"
        
    except Exception as e:
        return f"Error: {str(e)}"


@app.route('/recalcular_variable_abonos/<int:credito_id>')
def recalcular_variable_abonos(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)

    if credito.tipo_cuota != 'VARIABLE':
        return "Este recalculo solo aplica para créditos de cuota variable"

    ultima_pagada = Cuota.query.filter(
        Cuota.credito_id == credito.id,
        Cuota.estado == 'PAGADA'
    ).order_by(Cuota.numero.desc()).first()

    if not ultima_pagada:
        return "No se encontró una cuota pagada como punto de partida"

    recalcular_cuotas_variables_pendientes(
        credito=credito,
        cuota_actual_numero=ultima_pagada.numero,
        fecha_base=ultima_pagada.fecha_pago
    )

    actualizar_mora_credito(credito, date.today())

    db.session.commit()

    return redirect(url_for('ver_cuotas', credito_id=credito.id))

@app.route('/ver_recibo_abono_capital/<int:abono_id>')
def ver_recibo_abono_capital(abono_id):
    if 'user' not in session:
        return redirect('/login')

    abono = AbonoCapital.query.get_or_404(abono_id)
    credito = Credito.query.get_or_404(abono.credito_id)

    return render_template(
        'recibo_abono_capital.html',
        abono=abono,
        credito=credito,
        cliente=credito
    )

@app.route('/ver_recibo_inyeccion_capital/<int:inyeccion_id>')
def ver_recibo_inyeccion_capital(inyeccion_id):
    if 'user' not in session:
        return redirect('/login')

    inyeccion = InyeccionCapital.query.get_or_404(inyeccion_id)
    credito = Credito.query.get_or_404(inyeccion.credito_id)

    return render_template(
        'recibo_inyeccion_capital.html',
        inyeccion=inyeccion,
        credito=credito
    )

@app.route('/ver_pagare/<int:credito_id>')
def ver_pagare(credito_id):
    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)

    cuotas = Cuota.query.filter_by(
        credito_id=credito.id
    ).order_by(Cuota.numero.asc()).all()

    primera_cuota = cuotas[0] if cuotas else None
    ultima_cuota = cuotas[-1] if cuotas else None

    total_inyecciones = sum(i.valor for i in credito.inyecciones_capital) if credito.inyecciones_capital else 0

    valor_pagare = (credito.monto_financiado or 0) + total_inyecciones
    plazo_meses = credito.cuotas or len(cuotas)

    fecha_suscripcion = credito.fecha_creacion.date() if isinstance(credito.fecha_creacion, datetime) else credito.fecha_creacion

    fecha_inicial_pagos = primera_cuota.fecha_pago if primera_cuota else credito.fecha_creacion
    fecha_vencimiento_final = ultima_cuota.fecha_pago if ultima_cuota else credito.fecha_creacion

    if isinstance(fecha_inicial_pagos, datetime):
        fecha_inicial_pagos = fecha_inicial_pagos.date()

    if isinstance(fecha_vencimiento_final, datetime):
        fecha_vencimiento_final = fecha_vencimiento_final.date()

    cuota_mensual = ultima_cuota.valor_cuota if ultima_cuota else 0
    interes_mensual = credito.interes or 0
    dia_pago = fecha_inicial_pagos.day if fecha_inicial_pagos else ''

    try:
        valor_pagare_letras = numero_a_letras(int(valor_pagare))
    except:
        valor_pagare_letras = ""

    return render_template(
        'pagare_credito.html',
        volver_url=url_for('ver_cuotas', credito_id=credito.id),
        credito=credito,
        desde_creacion=False,
        lugar_suscripcion="Ibagué - Tolima",
        fecha_suscripcion_texto=fecha_suscripcion.strftime('%d/%m/%Y') if fecha_suscripcion else '',
        fecha_carta_texto=fecha_suscripcion.strftime('%d/%m/%Y') if fecha_suscripcion else '',
        valor_pagare=valor_pagare,
        valor_pagare_letras=valor_pagare_letras,
        plazo_meses=plazo_meses,
        dia_pago=dia_pago,
        fecha_inicial_pagos_texto=fecha_inicial_pagos.strftime('%d/%m/%Y') if fecha_inicial_pagos else '',
        fecha_vencimiento_final_texto=fecha_vencimiento_final.strftime('%d/%m/%Y') if fecha_vencimiento_final else '',
        cuota_mensual=cuota_mensual,
        interes_mensual=interes_mensual
    )

@app.route('/reversar_abono_capital/<int:abono_id>', methods=['POST'])
def reversar_abono_capital(abono_id):
    if 'user' not in session:
        return redirect('/login')

    abono = AbonoCapital.query.get_or_404(abono_id)
    credito = Credito.query.get_or_404(abono.credito_id)

    motivo = request.form.get('motivo_reversion', '').strip()

    if not motivo:
        flash("Debes escribir el motivo de la reversión.", "error")
        return redirect(url_for('ver_cuotas', credito_id=credito.id))

    fecha_abono = abono.fecha.date() if isinstance(abono.fecha, datetime) else abono.fecha

    cuota_afectada = Cuota.query.filter(
        Cuota.credito_id == credito.id,
        Cuota.fecha_pago >= fecha_abono
    ).order_by(Cuota.numero.asc()).first()

    abono.activo = False
    abono.reversado = True
    abono.motivo_reversion = motivo
    abono.fecha_reversion = datetime.now()

    credito.saldo_actual = round((credito.saldo_actual or 0) + (abono.valor or 0), 2)

    db.session.commit()

    if cuota_afectada:

        numero_base = max((cuota_afectada.numero or 1) - 1, 0)

        cuota_base = Cuota.query.filter(
            Cuota.credito_id == credito.id,
            Cuota.numero == numero_base
        ).first()

        if cuota_base:
            fecha_base = cuota_base.fecha_pago
        else:
            fecha_base = credito.fecha_creacion

        if credito.tipo_cuota == 'VARIABLE' and credito.tipo_interes == 'VARIABLE':
            recalcular_cuotas_variables_pendientes(
                credito=credito,
                cuota_actual_numero=numero_base,
                fecha_base=fecha_base
            )
        else:
            recalcular_cuotas_pendientes(
                credito=credito,
                cuota_actual_numero=numero_base,
                fecha_base=fecha_base
            )

    db.session.commit()

    flash("Abono a capital reversado correctamente.", "success")
    return redirect(url_for('ver_cuotas', credito_id=credito.id))

@app.route('/editar_cliente_credito/<int:credito_id>', methods=['GET', 'POST'])
def editar_cliente_credito(credito_id):

    if 'user' not in session:
        return redirect('/login')

    credito = Credito.query.get_or_404(credito_id)

    if request.method == 'POST':
        credito.cliente = request.form.get('cliente')
        credito.telefono_1 = request.form.get('telefono_1')
        credito.telefono_2 = request.form.get('telefono_2')
        credito.prefijo_1 = request.form.get('prefijo_1')
        credito.prefijo_2 = request.form.get('prefijo_2')
        credito.direccion_cliente = request.form.get('direccion_cliente')
        credito.correo_cliente = request.form.get('correo_cliente')

        db.session.commit()

        flash('Datos actualizados correctamente', 'success')

        return redirect(url_for('ver_cuotas', credito_id=credito.id))

    return render_template(
        'editar_cliente_credito.html',
        credito=credito
    )

@app.route('/exportar_clientes_sede/<sede>')
def exportar_clientes_sede(sede):
    if 'user' not in session:
        return redirect('/login')

    creditos = Credito.query.filter_by(sede=sede).order_by(Credito.cliente.asc()).all()

    filas = []

    for credito in creditos:
        cuotas = Cuota.query.filter_by(credito_id=credito.id).all()

        if all(c.estado in ['PAGADA', 'LIQUIDADA'] for c in cuotas):
            continue

        filas.append({
            'Cliente': credito.cliente,
            'Cédula': credito.cedula_cliente,
            'Teléfono 1': credito.telefono_1,
            'Teléfono 2': credito.telefono_2,
            'Correo': credito.correo_cliente,
            'Dirección': credito.direccion_cliente,
            'Pagaré': credito.numero_pagare,
            'Sede': credito.sede
        })

    df = pd.DataFrame(filas)

    output = BytesIO()
    df.to_excel(output, index=False, sheet_name='Clientes activos')
    output.seek(0)

    return send_file(
        output,
        download_name=f'clientes_activos_{sede}.xlsx',
        as_attachment=True,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )

from openpyxl.utils import get_column_letter  # Asegúrate de tener esta importación al inicio de tu archivo

@app.route('/exportar_clientes_mora_sede/<sede>')
def exportar_clientes_mora_sede(sede):
    if 'user' not in session:
        return redirect('/login')

    sede = sede.strip().upper()
    hoy = date.today()

    creditos = Credito.query.filter_by(sede=sede).order_by(Credito.cliente.asc()).all()

    filas = []

    for credito in creditos:
        actualizar_mora_credito(credito, hoy)

        cuotas = Cuota.query.filter_by(credito_id=credito.id).all()

        cuotas_mora = [
            c for c in cuotas
            if c.estado == 'EN MORA'
        ]

        if not cuotas_mora:
            continue

        dias_mora = max((c.dias_mora for c in cuotas if hasattr(c, 'dias_mora')))

        # Capital pago puro: valor pagado na cuota menos o juros de mora correspondente
        total_pagado_capital = round(sum(
            max(0, (c.capital or 0) - (c.saldo_pendiente or 0))
            for c in cuotas 
        ), 2)

        saldo_pendiente_total = round(sum((c.saldo_pendiente or 0) + (c.interes_mora or 0) for c in cuotas), 2)

        deuda_fecha = round(sum(
            (c.saldo_pendiente or 0) + (c.interes_mora or 0)
            for c in cuotas
            if c.estado in ['PENDIENTE', 'EN MORA', 'ABONO']
            and (
                (c.fecha_pago.date() if isinstance(c.fecha_pago, datetime) else c.fecha_pago) <= hoy
            )
        ), 2)

        mora_total = round(sum(
            c.interes_mora or 0
            for c in cuotas_mora
        ), 2)

        cuotas_vencidas = len(cuotas_mora)

        filas.append({
            'Cliente': credito.cliente,
            'Cédula': credito.cedula_cliente,
            'Teléfono 1': credito.telefono_1,
            'Teléfono 2': credito.telefono_2,
            'Correo': credito.correo_cliente,
            'Dirección': credito.direccion_cliente,
            'Sede': credito.sede,
            'Pagaré': credito.numero_pagare,
            'Valor Crédito': credito.monto_financiado,
            'Valor pagado Capital': total_pagado_capital,
            'Saldo pendiente (Capital+Intereses)': saldo_pendiente_total,
            'Cuotas en mora': cuotas_vencidas,
            'Días mora': dias_mora,
            'Mora total': mora_total,
            'Deuda a la fecha': deuda_fecha
        })

    db.session.commit()

    df = pd.DataFrame(filas)

    output = BytesIO()
    
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Clientes en mora')
        
        worksheet = writer.sheets['Clientes en mora']
        
        columnas_dinero = [
            'Valor Crédito', 
            'Valor pagado Capital', 
            'Saldo pendiente (Capital+Intereses)', 
            'Mora total', 
            'Deuda a la fecha'
        ]
        
        # 1. Aplicar formato de moneda ($)
        for col_num, column_title in enumerate(df.columns, start=1):
            if column_title in columnas_dinero:
                for row in range(2, len(df) + 2):
                    celda = worksheet.cell(row=row, column=col_num)
                    if celda.value is not None:
                        celda.number_format = '"$"#,##0'

        # 2. CORRECCIÓN AQUÍ: Auto-ajustar usando get_column_letter
        for col_num, col in enumerate(worksheet.columns, start=1):
            max_len = max(len(str(cell.value or '')) for cell in col)
            col_letter = get_column_letter(col_num)  # Transforma el número de columna (1, 2, 3...) a letra (A, B, C...)
            worksheet.column_dimensions[col_letter].width = max(max_len + 4, 12)

    output.seek(0)

    return send_file(
        output,
        download_name=f'clientes_en_mora_{sede}.xlsx',
        as_attachment=True,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )

@app.route('/actualizar_moras_sede/<sede>')
def actualizar_moras_sede(sede):
    if 'user' not in session:
        return redirect('/login')

    sede = sede.strip().upper()
    hoy = date.today()

    creditos = Credito.query.filter_by(sede=sede).all()

    for credito in creditos:
        actualizar_mora_credito(credito, hoy)

    db.session.commit()

    flash(f"Moras actualizadas correctamente para la sede {sede}.", "success")
    return redirect(url_for('ver_creditos', sede=sede))

from models import db, Credito, Cuota, LlamadaCliente  # Asegúrate de importar LlamadaCliente

@app.route('/credito/<int:credito_id>/gestion-llamadas', methods=['GET'])
def ver_gestion_llamadas(credito_id):
    credito = Credito.query.get_or_404(credito_id)
    llamadas = LlamadaCliente.query.filter_by(credito_id=credito.id).order_by(LlamadaCliente.fecha_hora.desc()).all()
    return render_template('gestion_llamadas_cliente.html', credito=credito, llamadas=llamadas)

@app.route('/registrar_llamada/<int:credito_id>', methods=['POST'])
def registrar_llamada(credito_id):
    tipo_canal = request.form.get('tipo_canal')
    resultado = request.form.get('resultado')
    observacion_motivo = request.form.get('observacion_motivo')
    asesor = request.form.get('asesor_usuario')
    fecha_str = request.form.get('fecha_hora')
    
    # Convierte el string datetime-local a objeto datetime de Python
    fecha_dt = datetime.fromisoformat(fecha_str) if fecha_str else datetime.utcnow()

    nueva_llamada = LlamadaCliente(
        credito_id=credito_id,
        asesor_usuario=asesor,
        tipo_canal=tipo_canal,
        resultado=resultado,
        observacion_motivo=observacion_motivo,
        fecha_hora=fecha_dt
    )
    
    db.session.add(nueva_llamada)
    db.session.commit()
    flash('Gestión / llamada registrada con éxito.', 'success')
    return redirect(url_for('ver_gestion_llamadas', credito_id=credito_id))

from services.cobranza_whatsapp import ejecutar_cobranza_diaria

@app.route("/admin/probar-whatsapp")
def probar_whatsapp():
    # Primero prueba con modo_prueba=True para ver qué clientes detecta sin enviar nada real
    resultado = ejecutar_cobranza_diaria(modo_prueba=True)
    return resultado

import threading

@app.route('/api/cron/cobranza-whatsapp', methods=['POST'])
def cron_cobranza_whatsapp():
    token_recibido = request.headers.get('X-Cron-Token', '')
    token_esperado = os.environ.get('CRON_SECRET', '')
    if not token_esperado or token_recibido != token_esperado:
        return jsonify({'error': 'No autorizado'}), 401

    def tarea_cobranza_segundo_plano():
        with app.app_context():
            try:
                resultado = ejecutar_cobranza_diaria(actualizar_mora_fn=actualizar_mora_credito)
                print(f"[CRON WHATSAPP] Finalizado con exito: {resultado}", flush=True)
            except Exception as e:
                print(f"[CRON WHATSAPP] Error en ejecucion: {e}", flush=True)

    hilo = threading.Thread(target=tarea_cobranza_segundo_plano, daemon=True)
    hilo.start()

    return jsonify({
        'status': 'iniciado',
        'mensaje': 'Cobranza WhatsApp ejecutandose en segundo plano'
    }), 202

@app.route('/actualizar_llamada/<int:llamada_id>', methods=['POST'])
def actualizar_llamada(llamada_id):
    llamada = LlamadaCliente.query.get_or_404(llamada_id)
    
    llamada.tipo_canal = request.form.get('tipo_canal')
    llamada.resultado = request.form.get('resultado')
    llamada.observacion_motivo = request.form.get('observacion_motivo')
    llamada.asesor_usuario = request.form.get('asesor_usuario')
    
    fecha_str = request.form.get('fecha_hora')
    if fecha_str:
        llamada.fecha_hora = datetime.fromisoformat(fecha_str)
    
    db.session.commit()
    flash('Gestión actualizada con éxito.', 'success')
    return redirect(url_for('ver_gestion_llamadas', credito_id=llamada.credito_id))

if __name__ == "__main__":
    app.run(debug=True)

