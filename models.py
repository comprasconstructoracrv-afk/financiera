from flask_sqlalchemy import SQLAlchemy
from datetime import datetime
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()

# USUARIOS
class Usuario(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)
    rol = db.Column(db.String(20), nullable=False)

    def set_password(self, password):
        self.password = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password, password)

# CRÉDITOS
class Credito(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    numero_pagare = db.Column(db.Integer, nullable=True)
    cliente = db.Column(db.String(100), nullable=False)
    sede = db.Column(db.String(30), nullable=False, default='CRV')
    cedula_cliente = db.Column(db.String(30), nullable=True)
    prefijo_1 = db.Column(db.String(30), nullable=True, default='57')
    telefono_1 = db.Column(db.String(30), nullable=True)
    prefijo_2 = db.Column(db.String(30), nullable=True, default='57')
    telefono_2 = db.Column(db.String(30), nullable=True)
    direccion_cliente = db.Column(db.String(255), nullable=True)
    correo_cliente = db.Column(db.String(120), nullable=True)

    tiene_codeudor = db.Column(db.Boolean, default=False)
    codeudor_nombre = db.Column(db.String(100), nullable=True)
    codeudor_identificacion = db.Column(db.String(30), nullable=True)
    codeudor_direccion = db.Column(db.String(255), nullable=True)
    codeudor_telefono = db.Column(db.String(30), nullable=True)
    codeudor_correo = db.Column(db.String(120), nullable=True)

    monto = db.Column(db.Float, nullable=False)
    abono_inicial = db.Column(db.Float, default=0)
    monto_financiado = db.Column(db.Float, nullable=False)
    saldo_actual = db.Column(db.Float, nullable=False)
    interes = db.Column(db.Float, nullable=False)
    cuotas = db.Column(db.Integer, nullable=False)
    cuota_mensual = db.Column(db.Float)
        # Tipo de crédito / amortización
    tipo_cuota = db.Column(db.String(20), nullable=False, default='FIJA')  
    tipo_interes = db.Column(db.String(20), nullable=False, default='FIJO')
    permite_inyeccion_capital = db.Column(db.Boolean, nullable=False, default=False)
    tasa_mora_anual = db.Column(db.Float, nullable=False, default=0)
    tasa_mora_mensual = db.Column(db.Float, nullable=False, default=0)
    tasa_mora_diaria = db.Column(db.Float, nullable=False, default=0)
    fecha_creacion = db.Column(db.DateTime, default=datetime.utcnow)
    fecha_liquidacion = db.Column(db.DateTime, nullable=True)
    valor_liquidado = db.Column(db.Float, nullable=True)
    cuotas_rel = db.relationship('Cuota', backref='credito', cascade='all, delete-orphan', lazy=True)
    tipo_documento = db.Column(db.String(20), default='CC')

db.Index('idx_credito_sede_fecha', Credito.sede, Credito.fecha_creacion)

# CUOTAS
class Cuota(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    credito_id = db.Column(db.Integer, db.ForeignKey('credito.id'), nullable=False)
    numero = db.Column(db.Integer, nullable=False)
    fecha_pago = db.Column(db.DateTime, nullable=False)
    valor_cuota = db.Column(db.Float, nullable=False)
    saldo_inicial = db.Column(db.Float, nullable=False, default=0)
    capital = db.Column(db.Float, nullable=False)
    interes = db.Column(db.Float, nullable=False)
    saldo_restante = db.Column(db.Float, nullable=False)
    saldo_pendiente = db.Column(db.Float, nullable=False)
    tasa_mora_mensual_cuota = db.Column(db.Float, nullable=False, default=0)
    porcentaje_mora_aplicado = db.Column(db.Float, nullable=False, default=0)
    dias_mora = db.Column(db.Integer, default=0)
    interes_mora = db.Column(db.Float, default=0)
    total_cobro = db.Column(db.Float, default=0)
    dias_mora_historico = db.Column(db.Integer, default=0)
    interes_mora_historico = db.Column(db.Float, default=0)
    estado = db.Column(db.String(20), default='PENDIENTE')
    pagos_rel = db.relationship('Pago', backref='cuota', cascade='all, delete-orphan', lazy=True)

db.Index('idx_cuota_credito_fecha', Cuota.credito_id, Cuota.fecha_pago)

# PAGOS
class Pago(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    cuota_id = db.Column(db.Integer, db.ForeignKey('cuota.id'), nullable=False)
    fecha = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    valor = db.Column(db.Float, nullable=False)
    medio_pago = db.Column(db.String(50), nullable=False)

    # Desglose contable del pago
    valor_aplicado_mora = db.Column(db.Float, nullable=False, default=0)
    valor_aplicado_interes = db.Column(db.Float, nullable=False, default=0)
    valor_aplicado_capital = db.Column(db.Float, nullable=False, default=0)
    valor_aplicado_prepago_capital = db.Column(db.Float, nullable=False, default=0)

    # Auditoría básica
    observacion = db.Column(db.Text, nullable=True)
    tipo_pago = db.Column(db.String(30), nullable=True)
    dias_mora_pagados = db.Column(db.Integer, nullable=False, default=0)
    mora_generada_al_pago = db.Column(db.Float, nullable=False, default=0)
    saldo_pendiente_antes_pago = db.Column(db.Float, nullable=False, default=0)
    total_exigible_al_pago = db.Column(db.Float, nullable=False, default=0)
    numero_referencia = db.Column(db.String(100), unique=True, nullable=True)

    activo = db.Column(db.Boolean, default=True)
    reversado = db.Column(db.Boolean, default=False)
    motivo_reversion = db.Column(db.String(255), nullable=True)
    fecha_reversion = db.Column(db.DateTime, nullable=True)

db.Index('idx_pago_cuota_activo', Pago.cuota_id, Pago.activo, Pago.reversado)

class AbonoCapital(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    credito_id = db.Column(db.Integer, db.ForeignKey('credito.id'), nullable=False)
    fecha = db.Column(db.DateTime, nullable=False)
    valor = db.Column(db.Float, nullable=False)
    medio_pago = db.Column(db.String(100), nullable=False)
    observacion = db.Column(db.String(255), default='ABONO A CAPITAL')
    activo = db.Column(db.Boolean, default=True)
    reversado = db.Column(db.Boolean, default=False)
    motivo_reversion = db.Column(db.Text)
    fecha_reversion = db.Column(db.DateTime)

class ConfiguracionTasa(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(50), unique=True, nullable=False)
    tasa_anual = db.Column(db.Float, nullable=False, default=0)
    tasa_mensual = db.Column(db.Float, nullable=False, default=0)
    tasa_diaria = db.Column(db.Float, nullable=False, default=0)
    fecha_actualizacion = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class TasaPeriodo(db.Model):
    __table_args__ = (
        db.UniqueConstraint('anio', 'mes', name='uq_tasa_periodo_anio_mes'),
    )

    id = db.Column(db.Integer, primary_key=True)
    anio = db.Column(db.Integer, nullable=False)
    mes = db.Column(db.Integer, nullable=False)
    tasa_anual = db.Column(db.Float, nullable=False)
    tasa_mensual = db.Column(db.Float, nullable=False)
    tasa_diaria = db.Column(db.Float, nullable=False)

class TasaInteresVariable(db.Model):
    __table_args__ = (
        db.UniqueConstraint('anio', name='uq_tasa_interes_variable_anio'),
    )

    id = db.Column(db.Integer, primary_key=True)
    anio = db.Column(db.Integer, nullable=False)
    tasa_mensual = db.Column(db.Float, nullable=False)
    fecha_actualizacion = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class InyeccionCapital(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    credito_id = db.Column(db.Integer, db.ForeignKey('credito.id'), nullable=False)
    numero_cuota = db.Column(db.Integer, nullable=False)
    fecha = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    valor = db.Column(db.Float, nullable=False)
    observacion = db.Column(db.String(255), nullable=True)

    credito = db.relationship('Credito', backref='inyecciones_capital')

class Sede(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(80), unique=True, nullable=False)
    activa = db.Column(db.Boolean, default=True)
    fecha_creacion = db.Column(db.DateTime, default=datetime.utcnow)

class LlamadaCliente(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    credito_id = db.Column(db.Integer, db.ForeignKey('credito.id'), nullable=False)
    fecha_hora = db.Column(db.DateTime, default=datetime.utcnow)
    asesor_usuario = db.Column(db.String(100), nullable=False)  # session.get('user')
    tipo_canal = db.Column(db.String(50), nullable=False)
    resultado = db.Column(db.String(100), nullable=False)
    observacion_motivo = db.Column(db.Text, nullable=True)

class NotificacionWhatsApp(db.Model):
    __tablename__ = 'notificaciones_whatsapp'
    __table_args__ = (
        db.UniqueConstraint('credito_id', 'cuota_numero', 'tipo_alerta', 'fecha_envio', name='uq_notif_wsp_diaria'),
    )

    id = db.Column(db.Integer, primary_key=True)
    credito_id = db.Column(db.Integer, db.ForeignKey('credito.id'), nullable=False)
    pagare_numero = db.Column(db.String(50), nullable=True)
    cuota_numero = db.Column(db.Integer, default=0, nullable=False)
    tipo_alerta = db.Column(db.String(30), nullable=False)  # 'PREVENTIVO_5D' o 'MORA_CRITICA'
    telefono_destino = db.Column(db.String(30), nullable=False)
    fecha_envio = db.Column(db.Date, nullable=False)
    estado_envio = db.Column(db.String(20), nullable=False)  # 'ENVIADO', 'ERROR' o 'SIMULADO'
    respuesta_meta = db.Column(db.Text, nullable=True)
    creado_en = db.Column(db.DateTime, default=datetime.utcnow)

    credito = db.relationship('Credito', backref=db.backref('notificaciones_whatsapp', lazy=True))

class CambioTasaInteresCredito(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    credito_id = db.Column(db.Integer, db.ForeignKey('credito.id'), nullable=False)
    numero_cuota = db.Column(db.Integer, nullable=False)
    fecha_cambio = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    tasa_anterior = db.Column(db.Float, nullable=True)
    tasa_nueva = db.Column(db.Float, nullable=False)
    observacion = db.Column(db.String(255), nullable=True)
    fecha_registro = db.Column(db.DateTime, default=datetime.utcnow)

    credito = db.relationship('Credito', backref='cambios_tasa_interes')
    credito = db.relationship('Credito', backref=db.backref('llamadas', lazy='dynamic', cascade='all, delete-orphan'))

    def __repr__(self):
        return f"<Sede {self.nombre}>"