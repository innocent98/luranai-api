"""Database models package."""

from app.db.base import Base
from app.db.models.agent_device import AgentDevice, DevicePlatform
from app.db.models.api_key import APIKey, APIKeyType
from app.db.models.automation import (
    ActionAuthType,
    ActionExecution,
    ActionExecutionStatus,
    ActionTriggerSource,
    ActionSecret,
    TenantAutomationConfig,
    TenantAction,
    TenantActionStatus,
    TenantActionType,
)
from app.db.models.audit import (
    AnalyticsMetric,
    AuditEntry,
    AuditEntryKind,
    AuditEntryStatus,
    AuditLog,
    AuditReport,
    AuditScope,
    AuditStatus,
)
from app.db.models.conversation import (
    ConversationSession,
    Message,
    MessageRole,
    SessionStatus,
    Ticket,
    TicketPriority,
    TicketStatus,
)
from app.db.models.customer_engagement import (
    ChannelPostStatus,
    CustomerBusinessFollow,
    TenantChannelPost,
)
from app.db.models.customer_user import CustomerUser
from app.db.models.deletion_request import DeletionRequest, DeletionRequestedVia, DeletionScope
from app.db.models.email_notification import EmailNotification
from app.db.models.explore import ChannelPostReaction, ExploreEvent
from app.db.models.business_profile import BusinessProfile, BusinessProfileSource
from app.db.models.flow import (
    Flow,
    FlowExecution,
    FlowExecutionStatus,
    FlowStatus,
    FlowTemplate,
    FlowTriggerType,
)
from app.db.models.job import JobStatus, JobType, ProcessingJob
from app.db.models.knowledge import (
    ChunkVisibility,
    KnowledgeChunk,
    KnowledgeSource,
    SourceStatus,
    SourceType,
)
from app.db.models.billing_flag import BillingReviewFlag
from app.db.models.enterprise_offer import EnterpriseOffer
from app.db.models.payment import PaymentTransaction
from app.db.models.platform_admin import PlatformAdmin, PlatformAdminRole
from app.db.models.platform_email_campaign import (
    PlatformEmailCampaign,
    PlatformEmailCampaignRecipient,
)
from app.db.models.promotional_grant import AutoSignupGrantConfig, PromotionalGrant
from app.db.models.referral import (
    AttributionSource,
    BatchStatus,
    Marketer,
    MarketerStatus,
    PayoutBatch,
    PayoutItem,
    PayoutItemStatus,
    ReferralAttribution,
    ReferralConfig,
    ReferralReward,
    RewardStatus,
    SignupOrigin,
)
from app.db.models.review import FeedbackCategory, PlatformFeedback, RatingRequest, SessionRating
from app.db.models.subscription import SubscriptionHistory
from app.db.models.subscription_plan import SubscriptionPlan
from app.db.models.lead import Lead, LeadStatus
from app.db.models.meeting import Meeting, MeetingStatus
from app.db.models.quote import Quote, QuoteStatus
from app.db.models.notification_log import NotificationLog, NotifEvent, NotifChannel, NotifStatus
from app.db.models.offering import (
    LeadOfferingInterest,
    Offering,
    OfferingActivityDay,
    OfferingAvailability,
    OfferingImage,
    OfferingKind,
    OfferingMiss,
    OfferingPriceMode,
    OfferingStatus,
    OfferingVariant,
    TenantOfferingsSettings,
)
from app.db.models.site import (
    AssetSource,
    DomainKind,
    DomainStatus,
    SiteJobKind,
    SiteJobStatus,
    ReportReason,
    ReportStatus,
    Site,
    SiteAsset,
    SiteDomain,
    SiteGenerationJob,
    SitePendingAssetDeletion,
    SiteRetiredDomain,
    SiteRetiredSlug,
    SiteSlugAlias,
    SiteAddressChange,
    SiteReport,
    SiteStatus,
    SiteVersion,
    VersionAuthor,
    VersionSource,
)
from app.db.models.site_chat import (
    ChatRole,
    SiteBrief,
    SiteChatAttachment,
    SiteMessage,
    SiteThread,
)
from app.db.models.site_collection import (
    CollectionKind,
    CollectionStatus,
    EntrySource,
    EntryStatus,
    SiteCollection,
    SiteEntry,
)
from app.db.models.site_commerce import (
    EmailKind,
    EmailStatus,
    OrderStage,
    OrderStatus,
    PaymentMode,
    SiteDiscountCode,
    SiteOrder,
    SiteOrderEmail,
    SiteOrderLink,
    SitePaymentSettings,
    SiteShopSettings,
)
from app.db.models.kb_writer_usage import KbWriterUsage
from app.db.models.sales_agent_config import TenantSalesAgentConfig
from app.db.models.visit_analytics import DailyVisit

# Import all models to ensure they're registered with SQLAlchemy
from app.db.models.tenant import Tenant, TenantAIConfig, TenantCapabilities, TenantStatus
from app.db.models.user import AvailabilityStatus, DeletionStatus, User, UserRole
from app.db.models.visitor import DeviceType, Visitor, VisitorSession, VisitorSource
from app.db.models.whatsapp import (
    WhatsAppChat,
    WhatsAppConnection,
    WhatsAppContactExclusion,
    WhatsAppInboundMessage,
)

__all__ = [
    "Base",
    # Tenant models
    "Tenant",
    "TenantAIConfig",
    "TenantCapabilities",
    "TenantStatus",
    "Visitor",
    "VisitorSession",
    "VisitorSource",
    "DeviceType",
    "WhatsAppConnection",
    "WhatsAppChat",
    "WhatsAppInboundMessage",
    "WhatsAppContactExclusion",
    # Knowledge models
    "KnowledgeSource",
    "KnowledgeChunk",
    "SourceType",
    "SourceStatus",
    "ChunkVisibility",
    # Conversation models
    "ConversationSession",
    "Message",
    "Ticket",
    "SessionStatus",
    "MessageRole",
    "TicketStatus",
    "TicketPriority",
    # User models
    "User",
    "UserRole",
    "AvailabilityStatus",
    "DeletionStatus",
    "CustomerUser",
    "CustomerBusinessFollow",
    "TenantChannelPost",
    "ExploreEvent",
    "ChannelPostReaction",
    "ChannelPostStatus",
    # Platform admin models
    "PlatformAdmin",
    "PlatformAdminRole",
    "PlatformEmailCampaign",
    "PlatformEmailCampaignRecipient",
    # API Key models
    "APIKey",
    "APIKeyType",
    # Automation models
    "TenantAction",
    "TenantActionStatus",
    "TenantActionType",
    "ActionAuthType",
    "ActionExecution",
    "ActionExecutionStatus",
    "ActionTriggerSource",
    "ActionSecret",
    "TenantAutomationConfig",
    # Audit models
    "AuditLog",
    "AnalyticsMetric",
    # Auditor staging models
    "AuditReport",
    "AuditEntry",
    "AuditScope",
    "AuditStatus",
    "AuditEntryStatus",
    "AuditEntryKind",
    # Job models
    "ProcessingJob",
    "JobStatus",
    "JobType",
    # Review models
    "RatingRequest",
    "SessionRating",
    "PlatformFeedback",
    "FeedbackCategory",
    # Payment models
    "PaymentTransaction",
    "BillingReviewFlag",
    "EnterpriseOffer",
    # Subscription models
    "SubscriptionHistory",
    "SubscriptionPlan",
    # Promotional grant models
    "PromotionalGrant",
    "AutoSignupGrantConfig",
    # Referral program models
    "Marketer",
    "MarketerStatus",
    "AttributionSource",
    "ReferralAttribution",
    "ReferralReward",
    "RewardStatus",
    "PayoutBatch",
    "BatchStatus",
    "PayoutItem",
    "PayoutItemStatus",
    "SignupOrigin",
    "ReferralConfig",
    # Visit analytics models
    "DailyVisit",
    # Email notification models
    "EmailNotification",
    # Lead models
    "Lead",
    "LeadStatus",
    # Meeting models
    "Meeting",
    "MeetingStatus",
    # Quote models
    "Quote",
    "QuoteStatus",
    # Offerings catalog
    "Offering",
    "OfferingImage",
    "OfferingVariant",
    "OfferingActivityDay",
    "OfferingMiss",
    "OfferingKind",
    "OfferingPriceMode",
    "OfferingAvailability",
    "OfferingStatus",
    "TenantOfferingsSettings",
    "LeadOfferingInterest",
    "KbWriterUsage",
    # Sales agent config
    "TenantSalesAgentConfig",
    # Notification log models
    "NotificationLog",
    "NotifEvent",
    "NotifChannel",
    "NotifStatus",
    # Auditor models
    "BusinessProfile",
    "BusinessProfileSource",
    # Flow models
    "Flow",
    "FlowExecution",
    "FlowTemplate",
    "FlowStatus",
    "FlowTriggerType",
    "FlowExecutionStatus",
    # Agent caller models
    "AgentDevice",
    "DevicePlatform",
    # Account deletion models
    "DeletionRequest",
    "DeletionScope",
    "DeletionRequestedVia",
    # Site Builder
    "Site",
    "SiteStatus",
    "SiteVersion",
    "SiteDomain",
    "SiteAsset",
    "SiteGenerationJob",
    "SiteThread",
    "SiteMessage",
    "SiteBrief",
    "SiteChatAttachment",
    "ChatRole",
    "SitePendingAssetDeletion",
    "SiteRetiredDomain",
    "SiteRetiredSlug",
    "SiteSlugAlias",
    "SiteAddressChange",
    "SiteReport",
    "CollectionKind",
    "CollectionStatus",
    "EntrySource",
    "EntryStatus",
    "SiteCollection",
    "SiteEntry",
    "OrderStatus",
    "PaymentMode",
    "SiteDiscountCode",
    "SiteOrder",
    "SiteOrderEmail",
    "SiteOrderLink",
    "OrderStage",
    "EmailKind",
    "EmailStatus",
    "SitePaymentSettings",
    "SiteShopSettings",
    "VersionAuthor",
    "VersionSource",
    "SiteJobKind",
    "SiteJobStatus",
    "DomainKind",
    "DomainStatus",
    "AssetSource",
    "ReportReason",
    "ReportStatus",
]
