"""Modelo relacional do MIND2MATTER 3D PRINT FARM OS.

Todas as entidades de negócio carregam ``organization_id`` para isolamento multi-organização.
Tipos portáveis (JSON, String) permitem rodar os testes em SQLite e produção em PostgreSQL.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, new_id, utcnow


def pk() -> Mapped[str]:
    return mapped_column(String(32), primary_key=True, default=new_id)


def org_fk() -> Mapped[str]:
    return mapped_column(String(32), ForeignKey("organizations.id", ondelete="CASCADE"), index=True)


def created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=utcnow)


def updated() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


Money = Numeric(14, 4)


# --------------------------------------------------------------------------- organização e acesso
class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[str] = pk()
    name: Mapped[str] = mapped_column(String(160))
    timezone: Mapped[str] = mapped_column(String(64), default="America/Sao_Paulo")
    currency: Mapped[str] = mapped_column(String(8), default="BRL")
    # parâmetros: kwh_price, labor_hour_rate, default_marketplace_fee_pct, tax_pct, auto_dispatch, etc.
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = created()


class Role(Base):
    __tablename__ = "roles"
    id: Mapped[str] = pk()
    key: Mapped[str] = mapped_column(String(32), unique=True)  # admin | operator | finance | viewer
    name: Mapped[str] = mapped_column(String(64))
    permissions: Mapped[list] = mapped_column(JSON, default=list)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    role_id: Mapped[str] = mapped_column(String(32), ForeignKey("roles.id"))
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(160))
    password_hash: Mapped[str] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    extra_permissions: Mapped[list] = mapped_column(JSON, default=list)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = created()
    role: Mapped[Role] = relationship(lazy="joined")


class UserSession(Base):
    """Sessões (refresh tokens) — permitem listar e revogar dispositivos."""
    __tablename__ = "user_sessions"
    id: Mapped[str] = pk()
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    refresh_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_agent: Mapped[str | None] = mapped_column(String(300), nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = created()
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class NotificationPreference(Base):
    __tablename__ = "notification_preferences"
    __table_args__ = (UniqueConstraint("user_id", "event_type"),)
    id: Mapped[str] = pk()
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    event_type: Mapped[str] = mapped_column(String(64))  # print_finished, printer_offline, ...
    channels: Mapped[list] = mapped_column(JSON, default=lambda: ["in_app"])  # in_app, email, telegram, whatsapp, push
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


# --------------------------------------------------------------------------- gateways e impressoras
class Gateway(Base):
    __tablename__ = "gateways"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | online | offline | revoked
    token_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    pairing_code_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    pairing_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hostname: Mapped[str | None] = mapped_column(String(120), nullable=True)
    version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    platform: Mapped[str | None] = mapped_column(String(120), nullable=True)
    local_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    public_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seq: Mapped[int] = mapped_column(Integer, default=0)
    host_metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    discovered: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = created()


class Printer(Base):
    __tablename__ = "printers"
    __table_args__ = (UniqueConstraint("organization_id", "serial"),)
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    gateway_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("gateways.id", ondelete="SET NULL"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    brand: Mapped[str] = mapped_column(String(60))
    model: Mapped[str] = mapped_column(String(60))
    adapter: Mapped[str] = mapped_column(String(40))  # bambu_lan | moonraker | octoprint | ...
    serial: Mapped[str | None] = mapped_column(String(80), nullable=True)
    host: Mapped[str | None] = mapped_column(String(120), nullable=True)
    port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    credentials_enc: Mapped[str | None] = mapped_column(Text, nullable=True)  # AES-256-GCM
    options: Mapped[dict] = mapped_column(JSON, default=dict)  # lan_only, developer_mode, tls_fingerprint, ...
    build_volume: Mapped[dict] = mapped_column(JSON, default=dict)  # x, y, z em mm
    features: Mapped[list] = mapped_column(JSON, default=list)  # ams, camera, enclosure, multi_material
    power_watts: Mapped[float] = mapped_column(Float, default=150.0)
    purchase_price: Mapped[float] = mapped_column(Float, default=0.0)
    lifetime_hours: Mapped[float] = mapped_column(Float, default=5000.0)
    maintenance_cost_per_hour: Mapped[float] = mapped_column(Float, default=0.0)
    # estado vivo
    connection: Mapped[str] = mapped_column(String(16), default="unknown")  # unknown | online | offline
    status: Mapped[str] = mapped_column(String(16), default="offline")  # online idle printing paused finished error maintenance offline
    maintenance_mode: Mapped[bool] = mapped_column(Boolean, default=False)
    commands_validated: Mapped[bool] = mapped_column(Boolean, default=False)
    validation_report: Mapped[dict] = mapped_column(JSON, default=dict)
    loaded_material: Mapped[str | None] = mapped_column(String(32), nullable=True)
    loaded_color: Mapped[str | None] = mapped_column(String(32), nullable=True)
    current_job_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    state: Mapped[dict] = mapped_column(JSON, default=dict)  # última telemetria normalizada
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total_print_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    total_cycles: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()
    capabilities: Mapped[list["PrinterCapability"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class PrinterCapability(Base):
    """Capacidades efetivamente suportadas — informadas pelo adaptador/gateway, não presumidas."""
    __tablename__ = "printer_capabilities"
    __table_args__ = (UniqueConstraint("printer_id", "capability"),)
    id: Mapped[str] = pk()
    printer_id: Mapped[str] = mapped_column(String(32), ForeignKey("printers.id", ondelete="CASCADE"), index=True)
    capability: Mapped[str] = mapped_column(String(40))
    supported: Mapped[bool] = mapped_column(Boolean, default=False)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)  # confirmado com o equipamento
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    updated_at: Mapped[datetime] = updated()


class PrinterTelemetry(Base):
    __tablename__ = "printer_telemetry"
    __table_args__ = (Index("ix_telemetry_printer_ts", "printer_id", "ts"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organization_id: Mapped[str] = org_fk()
    printer_id: Mapped[str] = mapped_column(String(32), ForeignKey("printers.id", ondelete="CASCADE"))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16))
    nozzle_temp: Mapped[float | None] = mapped_column(Float, nullable=True)
    nozzle_target: Mapped[float | None] = mapped_column(Float, nullable=True)
    bed_temp: Mapped[float | None] = mapped_column(Float, nullable=True)
    bed_target: Mapped[float | None] = mapped_column(Float, nullable=True)
    progress: Mapped[float | None] = mapped_column(Float, nullable=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class PrinterEvent(Base):
    """Histórico de eventos (mudanças de estado, comandos, conexões)."""
    __tablename__ = "printer_events"
    __table_args__ = (Index("ix_events_org_ts", "organization_id", "ts"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organization_id: Mapped[str] = org_fk()
    printer_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("printers.id", ondelete="CASCADE"), nullable=True, index=True)
    gateway_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    kind: Mapped[str] = mapped_column(String(40))
    message: Mapped[str] = mapped_column(String(500))
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class PrinterCommand(Base):
    """Registro de comandos com chave de idempotência (proteção contra comandos duplicados)."""
    __tablename__ = "printer_commands"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    printer_id: Mapped[str] = mapped_column(String(32), ForeignKey("printers.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    action: Mapped[str] = mapped_column(String(32))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    idempotency_key: Mapped[str] = mapped_column(String(80), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending sent ok failed timeout
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    source: Mapped[str] = mapped_column(String(16), default="user")  # user | ai | automation | queue
    created_at: Mapped[datetime] = created()
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Camera(Base):
    __tablename__ = "cameras"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    printer_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("printers.id", ondelete="CASCADE"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(32))  # bambu_jpeg | bambu_rtsps | mjpeg_url | snapshot_url
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    snapshot_interval_s: Mapped[int] = mapped_column(Integer, default=60)
    ai_monitoring: Mapped[bool] = mapped_column(Boolean, default=False)
    last_snapshot_key: Mapped[str | None] = mapped_column(String(300), nullable=True)
    last_snapshot_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = created()


# --------------------------------------------------------------------------- arquivos, fila e trabalhos
class PrintFile(Base):
    __tablename__ = "print_files"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    filename: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(16))  # stl | 3mf | gcode | gcode.3mf | bgcode
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    storage_key: Mapped[str] = mapped_column(String(300))
    sliced: Mapped[bool] = mapped_column(Boolean, default=False)
    # metadados extraídos do arquivo: tempo, gramas, material, modelo de impressora alvo, placas...
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    uploaded_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = created()


class PrintJob(Base):
    __tablename__ = "print_jobs"
    __table_args__ = (Index("ix_jobs_org_status", "organization_id", "status"),)
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    name: Mapped[str] = mapped_column(String(200))
    file_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("print_files.id", ondelete="SET NULL"), nullable=True)
    product_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    order_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("orders.id", ondelete="SET NULL"), nullable=True, index=True)
    batch_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("production_batches.id", ondelete="SET NULL"), nullable=True)
    printer_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("printers.id", ondelete="SET NULL"), nullable=True, index=True)
    plate: Mapped[int] = mapped_column(Integer, default=1)
    units_per_plate: Mapped[int] = mapped_column(Integer, default=1)
    quantity: Mapped[int] = mapped_column(Integer, default=1)  # nº de execuções (placas)
    material: Mapped[str | None] = mapped_column(String(32), nullable=True)
    color: Mapped[str | None] = mapped_column(String(32), nullable=True)
    priority: Mapped[int] = mapped_column(Integer, default=3)  # 1 (urgente) .. 5 (baixa)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    estimated_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    estimated_grams: Mapped[float | None] = mapped_column(Float, nullable=True)
    compatible_models: Mapped[list] = mapped_column(JSON, default=list)
    required_features: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(16), default="draft")
    # draft | queued | assigned | sending | printing | paused | completed | failed | cancelled
    validation: Mapped[dict] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    created_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()


class PrintQueue(Base):
    """Posição de cada trabalho na fila (ordem manual + atribuição)."""
    __tablename__ = "print_queue"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    job_id: Mapped[str] = mapped_column(String(32), ForeignKey("print_jobs.id", ondelete="CASCADE"), unique=True)
    position: Mapped[int] = mapped_column(Integer, default=0, index=True)
    assigned_printer_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("printers.id", ondelete="SET NULL"), nullable=True)
    assignment_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)  # auto | manual
    assignment_reason: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = created()


class PrintHistory(Base):
    """Cada execução real observada em uma impressora (inclusive as iniciadas fora do sistema)."""
    __tablename__ = "print_history"
    __table_args__ = (Index("ix_history_org_started", "organization_id", "started_at"),)
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    printer_id: Mapped[str] = mapped_column(String(32), ForeignKey("printers.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("print_jobs.id", ondelete="SET NULL"), nullable=True)
    file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outcome: Mapped[str] = mapped_column(String(16), default="running")  # running success failed cancelled interrupted
    print_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    grams_estimated: Mapped[float | None] = mapped_column(Float, nullable=True)
    grams_actual: Mapped[float | None] = mapped_column(Float, nullable=True)
    material: Mapped[str | None] = mapped_column(String(32), nullable=True)
    color: Mapped[str | None] = mapped_column(String(32), nullable=True)
    spool_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    units: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="observed")  # observed | dispatched


# --------------------------------------------------------------------------- materiais
class Material(Base):
    __tablename__ = "materials"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    type: Mapped[str] = mapped_column(String(32))  # PLA, PLA+, PETG, ABS, ASA, TPU, ...
    brand: Mapped[str] = mapped_column(String(80))
    manufacturer: Mapped[str | None] = mapped_column(String(80), nullable=True)
    color: Mapped[str] = mapped_column(String(40))
    color_hex: Mapped[str | None] = mapped_column(String(9), nullable=True)
    diameter_mm: Mapped[float] = mapped_column(Float, default=1.75)
    density_g_cm3: Mapped[float | None] = mapped_column(Float, nullable=True)
    low_stock_grams: Mapped[float] = mapped_column(Float, default=1000.0)
    created_at: Mapped[datetime] = created()


class FilamentSpool(Base):
    __tablename__ = "filament_spools"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    material_id: Mapped[str] = mapped_column(String(32), ForeignKey("materials.id", ondelete="CASCADE"), index=True)
    code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    initial_grams: Mapped[float] = mapped_column(Float)
    remaining_grams: Mapped[float] = mapped_column(Float)
    reserved_grams: Mapped[float] = mapped_column(Float, default=0.0)
    price: Mapped[float] = mapped_column(Float)  # preço pago pela bobina (BRL)
    supplier: Mapped[str | None] = mapped_column(String(120), nullable=True)
    purchased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lot: Mapped[str | None] = mapped_column(String(60), nullable=True)
    printer_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("printers.id", ondelete="SET NULL"), nullable=True)
    ams_slot: Mapped[str | None] = mapped_column(String(16), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="stock")  # stock | loaded | empty | archived
    created_at: Mapped[datetime] = created()
    material: Mapped[Material] = relationship(lazy="joined")


class SpoolConsumption(Base):
    __tablename__ = "spool_consumption"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organization_id: Mapped[str] = org_fk()
    spool_id: Mapped[str] = mapped_column(String(32), ForeignKey("filament_spools.id", ondelete="CASCADE"), index=True)
    history_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    grams: Mapped[float] = mapped_column(Float)
    kind: Mapped[str] = mapped_column(String(16), default="estimated")  # estimated | actual | adjustment
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)


# --------------------------------------------------------------------------- produtos, pedidos e produção
class Product(Base):
    __tablename__ = "products"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    sku: Mapped[str | None] = mapped_column(String(60), nullable=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    file_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("print_files.id", ondelete="SET NULL"), nullable=True)
    material_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    color: Mapped[str | None] = mapped_column(String(40), nullable=True)
    grams_per_unit: Mapped[float] = mapped_column(Float, default=0.0)
    print_minutes_per_plate: Mapped[float] = mapped_column(Float, default=0.0)
    units_per_plate: Mapped[int] = mapped_column(Integer, default=1)
    labor_minutes_per_unit: Mapped[float] = mapped_column(Float, default=0.0)
    packaging_cost: Mapped[float] = mapped_column(Float, default=0.0)
    other_cost: Mapped[float] = mapped_column(Float, default=0.0)
    sale_price: Mapped[float] = mapped_column(Float, default=0.0)
    marketplace_fee_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    compatible_models: Mapped[list] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = created()


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("organization_id", "code"),)
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    code: Mapped[str] = mapped_column(String(40))
    customer: Mapped[str] = mapped_column(String(200))
    channel: Mapped[str] = mapped_column(String(32), default="direto")  # direto | mercado_livre | ...
    external_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    product_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    material: Mapped[str | None] = mapped_column(String(32), nullable=True)
    color: Mapped[str | None] = mapped_column(String(40), nullable=True)
    file_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("print_files.id", ondelete="SET NULL"), nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    priority: Mapped[int] = mapped_column(Integer, default=3)
    estimated_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    sale_price: Mapped[float | None] = mapped_column(Float, nullable=True)  # valor total do pedido
    assigned_printer_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="received")
    units_done: Mapped[int] = mapped_column(Integer, default=0)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OrderStatusLog(Base):
    __tablename__ = "order_status_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(String(32), ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(24))
    user_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProductionBatch(Base):
    __tablename__ = "production_batches"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    code: Mapped[str] = mapped_column(String(40), index=True)
    product_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    order_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("orders.id", ondelete="SET NULL"), nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(16), default="planned")  # planned | in_progress | done | cancelled
    created_at: Mapped[datetime] = created()


class ProductionUnit(Base):
    """Rastreabilidade por unidade: qual lote, impressora, execução e bobina produziram a peça."""
    __tablename__ = "production_units"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    batch_id: Mapped[str] = mapped_column(String(32), ForeignKey("production_batches.id", ondelete="CASCADE"), index=True)
    serial: Mapped[str] = mapped_column(String(60), index=True)
    history_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    printer_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    spool_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending printed approved rejected packed shipped
    created_at: Mapped[datetime] = created()


# --------------------------------------------------------------------------- financeiro
class Cost(Base):
    """Custos apurados por execução (filamento, energia, máquina...)."""
    __tablename__ = "costs"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    history_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    order_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    product_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    printer_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    category: Mapped[str] = mapped_column(String(24))  # filament energy depreciation maintenance labor packaging
    amount: Mapped[float] = mapped_column(Float)
    basis: Mapped[str] = mapped_column(String(16), default="estimated")  # estimated | actual
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    details: Mapped[dict] = mapped_column(JSON, default=dict)


class Expense(Base):
    __tablename__ = "expenses"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    category: Mapped[str] = mapped_column(String(40))
    description: Mapped[str] = mapped_column(String(200))
    amount: Mapped[float] = mapped_column(Float)
    date: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    printer_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    recurring: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = created()


# --------------------------------------------------------------------------- manutenção
class MaintenancePlan(Base):
    __tablename__ = "maintenance_plans"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    name: Mapped[str] = mapped_column(String(160))
    brand: Mapped[str | None] = mapped_column(String(60), nullable=True)
    model: Mapped[str | None] = mapped_column(String(60), nullable=True)
    printer_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    task_type: Mapped[str] = mapped_column(String(32))  # limpeza lubrificacao troca revisao calibracao
    every_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    every_cycles: Mapped[int | None] = mapped_column(Integer, nullable=True)
    every_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class MaintenanceRecord(Base):
    __tablename__ = "maintenance_records"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    printer_id: Mapped[str] = mapped_column(String(32), ForeignKey("printers.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    task_type: Mapped[str] = mapped_column(String(32))
    description: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(16), default="done")  # pending | done
    cost: Mapped[float] = mapped_column(Float, default=0.0)
    hours_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    cycles_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    parts: Mapped[str | None] = mapped_column(String(300), nullable=True)
    performed_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    performed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = created()


# --------------------------------------------------------------------------- notificações, IA, automação, auditoria
class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notif_user_read", "user_id", "read_at"),)
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    user_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    event_type: Mapped[str] = mapped_column(String(64))
    severity: Mapped[str] = mapped_column(String(16), default="info")  # info attention alert critical
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(String(1000), default="")
    link: Mapped[str | None] = mapped_column(String(300), nullable=True)
    dedupe_key: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    delivered: Mapped[dict] = mapped_column(JSON, default=dict)  # canal -> status
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = created()


class AIAlert(Base):
    __tablename__ = "ai_alerts"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    printer_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("printers.id", ondelete="CASCADE"), nullable=True, index=True)
    job_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    history_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    kind: Mapped[str] = mapped_column(String(40))  # spaghetti layer_shift adhesion no_extrusion thermal stall connection_lost interruption
    level: Mapped[str] = mapped_column(String(16))  # info attention alert critical
    source: Mapped[str] = mapped_column(String(16))  # telemetry | vision | gateway
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    title: Mapped[str] = mapped_column(String(200))
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    probable_cause: Mapped[str | None] = mapped_column(String(500), nullable=True)
    recommendation: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | acknowledged | dismissed | resolved
    false_positive: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    created_at: Mapped[datetime] = created()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AIConversation(Base):
    __tablename__ = "ai_conversations"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200), default="Nova conversa")
    messages: Mapped[list] = mapped_column(JSON, default=list)  # [{role, content, ts, tools?}]
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()


class AIAction(Base):
    """Ação sugerida pela IA (ou automação) aguardando aprovação humana."""
    __tablename__ = "ai_actions"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    conversation_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    action: Mapped[str] = mapped_column(String(40))  # pause_print resume_print cancel_print assign_job dispatch_job set_priority
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    rationale: Mapped[str] = mapped_column(String(1000), default="")
    critical: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending approved rejected executed failed
    requested_by: Mapped[str] = mapped_column(String(16), default="ai")
    decided_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = created()


class AutomationRule(Base):
    __tablename__ = "automation_rules"
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    name: Mapped[str] = mapped_column(String(160))
    trigger: Mapped[str] = mapped_column(String(48))  # print_finished printer_idle low_stock gateway_offline order_overdue maintenance_due print_failed
    conditions: Mapped[dict] = mapped_column(JSON, default=dict)
    action: Mapped[str] = mapped_column(String(48))  # notify check_queue raise_priority create_maintenance_task suggest_dispatch
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    run_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = created()


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_org_ts", "organization_id", "ts"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organization_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    user_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    actor: Mapped[str] = mapped_column(String(32), default="user")  # user ai automation gateway system
    action: Mapped[str] = mapped_column(String(80))
    entity: Mapped[str | None] = mapped_column(String(40), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Integration(Base):
    __tablename__ = "integrations"
    __table_args__ = (UniqueConstraint("organization_id", "provider"),)
    id: Mapped[str] = pk()
    organization_id: Mapped[str] = org_fk()
    provider: Mapped[str] = mapped_column(String(40))  # telegram email whatsapp webhook mercado_livre anthropic
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    config: Mapped[dict] = mapped_column(JSON, default=dict)  # não sensível
    secrets_enc: Mapped[str | None] = mapped_column(Text, nullable=True)  # sensível, criptografado
    status: Mapped[str] = mapped_column(String(24), default="not_configured")
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    updated_at: Mapped[datetime] = updated()
