"""Model registry.

Importing this package registers every table on ``Base.metadata``, which is what
Alembic autogenerate and the test fixtures rely on. Import order follows the
dependency graph so relationship resolution never needs a forward reference.
"""
from app.db.base import Base
from app.models.auth import ApiKey, PasswordResetToken, RefreshToken
from app.models.billing import BillingAccount, Plan, StripeEvent, Transaction, Wallet
from app.models.calling import Assistant, Call, Campaign, CampaignLead
from app.models.crm import Customer, CustomerNote, Suppression
from app.models.enums import (
    AccountStatus,
    Attestation,
    AutomationAction,
    AutomationRunOutcome,
    BillingMode,
    CallDirection,
    CallKind,
    CallOutcome,
    CallStatus,
    CampaignStatus,
    HealthStatus,
    LeadStatus,
    NumberAssignment,
    NumberInboundPolicy,
    NumberStatus,
    Provider,
    ReputationEventType,
    Role,
    RuntimeSessionKind,
    RuntimeSessionState,
    SupervisorMode,
    SupervisorSessionStatus,
    SuppressionReason,
    TenantStatus,
    TransactionStatus,
    TransactionType,
    TransferStatus,
    TransferType,
    UserDevice,
    WebhookDeliveryStatus,
    WebhookEvent,
)
from app.models.runtime import RuntimeSession
from app.models.telephony import (
    CallTransferLog,
    CarrierTrunk,
    NumberReputationEvent,
    PhoneNumber,
    Queue,
    SupervisorSession,
)
from app.models.tenancy import (
    AuditLog,
    AutomationRule,
    AutomationRun,
    Tenant,
    TenantSettings,
    User,
    WebhookDelivery,
)

__all__ = [
    "Base",
    # tenancy
    "Tenant",
    "TenantSettings",
    "AutomationRule",
    "AutomationRun",
    "AutomationAction",
    "AutomationRunOutcome",
    "WebhookDelivery",
    "User",
    "AuditLog",
    # auth
    "RefreshToken",
    "PasswordResetToken",
    "ApiKey",
    # crm
    "Customer",
    "CustomerNote",
    "Suppression",
    # calling
    "Assistant",
    "Campaign",
    "CampaignLead",
    "Call",
    # telephony
    "CarrierTrunk",
    "PhoneNumber",
    "NumberReputationEvent",
    "Queue",
    "CallTransferLog",
    "SupervisorSession",
    # voice runtime
    "RuntimeSession",
    # billing
    "BillingAccount",
    "Plan",
    "StripeEvent",
    "Wallet",
    "Transaction",
    # enums
    "Attestation",
    "CallDirection",
    "CallKind",
    "CallOutcome",
    "CallStatus",
    "CampaignStatus",
    "HealthStatus",
    "LeadStatus",
    "NumberAssignment",
    "NumberInboundPolicy",
    "NumberStatus",
    "WebhookDeliveryStatus",
    "WebhookEvent",
    "Provider",
    "ReputationEventType",
    "RuntimeSessionKind",
    "RuntimeSessionState",
    "Role",
    "SupervisorMode",
    "SupervisorSessionStatus",
    "SuppressionReason",
    "TenantStatus",
    "TransactionStatus",
    "TransactionType",
    "AccountStatus",
    "BillingMode",
    "TransferStatus",
    "TransferType",
    "UserDevice",
]
