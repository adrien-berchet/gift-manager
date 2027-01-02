"""Views module - exports all views for backward compatibility."""

# Common utilities
# Base classes (not typically imported directly, but available if needed)
from .account_links import FriendLinkPersonView
from .account_links import PersonDismissLinkSuggestionView
from .account_links import PersonLinkAccountView
from .base import BaseCreateView
from .base import BaseDeleteView
from .base import BaseDetailView
from .base import BaseListView
from .base import BaseUpdateView
from .base import CancelToPreviousMixin
from .base import ContextPermissionMixin
from .base import CreatePermissionMixin
from .base import DeleteSharedMixin
from .base import EditPermissionMixin
from .base import FilterByUserMixin
from .base import GetObjectByTokenMixin
from .base import SharedUsersMixin
from .capture import CaptureView
from .common import global_search
from .common import home
from .common import news_seen
from .common import recent_search_items

# Contact import views
from .contact_import import ContactImportPreviewView
from .contact_import import ContactImportUploadView
from .contact_import import contact_import_cancel

# Event views
from .event import EventCreateView
from .event import EventDeleteView
from .event import EventDetailView
from .event import EventListView
from .event import EventUpdateView
from .event import event_plan_again
from .expected_recipients import expected_recipients_add
from .expected_recipients import expected_recipients_add_group
from .expected_recipients import expected_recipients_remove
from .expected_recipients import expected_recipients_remove_group
from .expected_recipients import expected_recipients_window

# Gift views
from .gift import GiftCreateView
from .gift import GiftDeleteView
from .gift import GiftDetailView
from .gift import GiftListView
from .gift import GiftUpdateView

# GiftTag views
from .gift_history import person_gift_history
from .gift_history import person_group_gift_history
from .gift_history import repeat_gift_hint
from .gift_tag import GiftTagCreateView
from .gift_tag import GiftTagDeleteView
from .gift_tag import GiftTagDetailView
from .gift_tag import GiftTagExplorerView
from .gift_tag import GiftTagUpdateView
from .group_gifts import relation_group_gift_contributor_add
from .group_gifts import relation_group_gift_contributor_amount
from .group_gifts import relation_group_gift_contributor_remove
from .group_gifts import relation_group_gift_contributor_toggle_paid
from .group_gifts import relation_group_gift_mode
from .group_gifts import relation_group_gift_toggle
from .help import HelpIndexView
from .help import HelpTopicView
from .i18n import set_language
from .i18n import translate_url_safe

# Person views
from .person import PersonCreateView
from .person import PersonDeleteView
from .person import PersonDetailView
from .person import PersonListView
from .person import PersonUpdateView

# PersonGroup views
from .person_group import PersonGroupCreateView
from .person_group import PersonGroupDeleteView
from .person_group import PersonGroupDetailView
from .person_group import PersonGroupExplorerView
from .person_group import PersonGroupListView
from .person_group import PersonGroupUpdateView
from .person_group import add_multiple_child_groups_to_group
from .person_group import add_multiple_persons_to_group
from .person_group import remove_person_from_group
from .person_group import reparent_group
from .plan_coordination import relation_claim
from .plan_coordination import relation_comment_add
from .plan_coordination import relation_comment_delete
from .plan_coordination import relation_release

# Profile views
from .profile import AcceptInvitationView
from .profile import CancelInvitationView
from .profile import ConfirmRemoveFriendView
from .profile import DeleteTastesDraftView
from .profile import HideGettingStartedView
from .profile import HideTastesReminderView
from .profile import InvitationExpiredView
from .profile import ProfileAccountView
from .profile import ProfileDetailView
from .profile import ProfileFriendsView
from .profile import ProfilePreferencesView
from .profile import ProfileRemindersView
from .profile import ProfileTastesView
from .profile import RemoveFriendView
from .profile import SendInvitationView
from .profile import ShareTastesDraftView
from .profile import ShowGettingStartedView
from .profile import UpdateAppPreferencesView
from .profile import UpdateProfilePreferencesView
from .profile import WriteTastesDraftView

# Public gift list views
from .public_lists import public_list_cancel
from .public_lists import public_list_cancel_promise
from .public_lists import public_list_change_offer
from .public_lists import public_list_choose
from .public_lists import public_list_close
from .public_lists import public_list_confirm
from .public_lists import public_list_create
from .public_lists import public_list_delete
from .public_lists import public_list_detail
from .public_lists import public_list_edit
from .public_lists import public_list_forget_guest
from .public_lists import public_list_guest
from .public_lists import public_list_item_add
from .public_lists import public_list_item_edit
from .public_lists import public_list_item_remove
from .public_lists import public_list_leave
from .public_lists import public_list_mark_bought
from .public_lists import public_list_mark_received
from .public_lists import public_list_open
from .public_lists import public_list_regenerate_link
from .public_lists import public_list_reserve
from .public_lists import public_list_shared
from .public_lists import public_lists

# Received gift views
from .received_gift import ReceivedGiftCreateView
from .received_gift import ReceivedGiftDeleteView
from .received_gift import ReceivedGiftDetailView
from .received_gift import ReceivedGiftListView
from .received_gift import ReceivedGiftShareReactionView
from .received_gift import ReceivedGiftThankedView
from .received_gift import ReceivedGiftToggleFulfillsWishView
from .received_gift import ReceivedGiftUpdateView
from .received_gift import RelationRevealView

# Recipient views
from .recipient import RecipientListView

# Relation views
from .relation import GiftRelationCreateView
from .relation import PersonGroupRelationCreateView
from .relation import PersonRelationCreateView
from .relation import RelationAdvancedListView
from .relation import RelationCreateView
from .relation import RelationDeleteView
from .relation import RelationDetailView
from .relation import RelationListView
from .relation import RelationStatusDetailView
from .relation import RelationStatusListView
from .relation import RelationUpdateView
from .relation import gift_plan_dates
from .relation import relation_quick_action
from .relation import relation_quick_action_undo
from .relation import relation_reaction
from .relation import relations_mark_given
from .relation import surprise_default_hint
from .relation import update_relation_status

# Reminder views
from .reminders import DigestUnsubscribeView
from .reminders import DisableCalendarFeedView
from .reminders import RegenerateCalendarFeedView
from .reminders import ReminderOfferView
from .reminders import UpdateReminderPreferencesView
from .reminders import calendar_feed
from .secret_santa import SecretSantaStopEmailsView
from .secret_santa import secret_santa_add_latecomer
from .secret_santa import secret_santa_attach_confirm
from .secret_santa import secret_santa_attach_start
from .secret_santa import secret_santa_close
from .secret_santa import secret_santa_create
from .secret_santa import secret_santa_decline
from .secret_santa import secret_santa_delete
from .secret_santa import secret_santa_detach
from .secret_santa import secret_santa_detail
from .secret_santa import secret_santa_draw
from .secret_santa import secret_santa_edit
from .secret_santa import secret_santa_invite
from .secret_santa import secret_santa_list
from .secret_santa import secret_santa_note
from .secret_santa import secret_santa_pairings
from .secret_santa import secret_santa_participant
from .secret_santa import secret_santa_participant_add
from .secret_santa import secret_santa_participant_edit
from .secret_santa import secret_santa_participant_import
from .secret_santa import secret_santa_participant_remove
from .secret_santa import secret_santa_plan_gift
from .secret_santa import secret_santa_put_back
from .secret_santa import secret_santa_regenerate_link
from .secret_santa import secret_santa_rejoin
from .secret_santa import secret_santa_remove_redraw
from .secret_santa import secret_santa_remove_repair
from .secret_santa import secret_santa_send_again
from .secret_santa import secret_santa_set_delete
from .secret_santa import secret_santa_set_save
from .secret_santa import secret_santa_share
from .secret_santa import secret_santa_show_link
from .secret_santa import secret_santa_wish_add
from .secret_santa import secret_santa_wish_delete

# Sharing views
from .share_panel import ShareObjectView
from .sharing import ShareObjectsView

# Suggestions views
from .suggestions import dismissed_url_for
from .suggestions import ideas_url_for
from .suggestions import purge_url_for
from .suggestions import recipient_suggestion_accept
from .suggestions import recipient_suggestion_dismiss
from .suggestions import recipient_suggestion_ideas
from .suggestions import recipient_suggestion_purge
from .suggestions import recipient_suggestion_restore
from .suggestions import recipient_suggestions
from .suggestions import recipient_suggestions_dismissed
from .suggestions import restore_url_for
from .suggestions import suggestions_url_for

# Wishlist views
from .wishlist import WishArchiveView
from .wishlist import WishClaimToggleView
from .wishlist import WishCreateView
from .wishlist import WishDeleteView
from .wishlist import WishlistShareDisableView
from .wishlist import WishlistShareRegenerateView
from .wishlist import WishListView
from .wishlist import WishPlanView
from .wishlist import WishUpdateView
from .wishlist import wishlist_guest

__all__ = [
    "AcceptInvitationView",
    "BaseCreateView",
    "BaseDeleteView",
    "BaseDetailView",
    "BaseListView",
    "BaseUpdateView",
    "CancelInvitationView",
    "CancelToPreviousMixin",
    "CaptureView",
    "ConfirmRemoveFriendView",
    "ContactImportPreviewView",
    "ContactImportUploadView",
    "ContextPermissionMixin",
    "CreatePermissionMixin",
    "DeleteSharedMixin",
    "DeleteTastesDraftView",
    "DigestUnsubscribeView",
    "DisableCalendarFeedView",
    "EditPermissionMixin",
    "EventCreateView",
    "EventDeleteView",
    "EventDetailView",
    "EventListView",
    "EventUpdateView",
    "FilterByUserMixin",
    "FriendLinkPersonView",
    "GetObjectByTokenMixin",
    "GiftCreateView",
    "GiftDeleteView",
    "GiftDetailView",
    "GiftListView",
    "GiftRelationCreateView",
    "GiftTagCreateView",
    "GiftTagDeleteView",
    "GiftTagDetailView",
    "GiftTagExplorerView",
    "GiftTagUpdateView",
    "GiftUpdateView",
    "HelpIndexView",
    "HelpTopicView",
    "HideGettingStartedView",
    "HideTastesReminderView",
    "InvitationExpiredView",
    "PersonCreateView",
    "PersonDeleteView",
    "PersonDetailView",
    "PersonDismissLinkSuggestionView",
    "PersonGroupCreateView",
    "PersonGroupDeleteView",
    "PersonGroupDetailView",
    "PersonGroupExplorerView",
    "PersonGroupListView",
    "PersonGroupRelationCreateView",
    "PersonGroupUpdateView",
    "PersonLinkAccountView",
    "PersonListView",
    "PersonRelationCreateView",
    "PersonUpdateView",
    "ProfileAccountView",
    "ProfileDetailView",
    "ProfileFriendsView",
    "ProfilePreferencesView",
    "ProfileRemindersView",
    "ProfileTastesView",
    "ReceivedGiftCreateView",
    "ReceivedGiftDeleteView",
    "ReceivedGiftDetailView",
    "ReceivedGiftListView",
    "ReceivedGiftShareReactionView",
    "ReceivedGiftThankedView",
    "ReceivedGiftToggleFulfillsWishView",
    "ReceivedGiftUpdateView",
    "RecipientListView",
    "RegenerateCalendarFeedView",
    "RelationAdvancedListView",
    "RelationCreateView",
    "RelationDeleteView",
    "RelationDetailView",
    "RelationListView",
    "RelationRevealView",
    "RelationStatusDetailView",
    "RelationStatusListView",
    "RelationUpdateView",
    "ReminderOfferView",
    "RemoveFriendView",
    "SecretSantaStopEmailsView",
    "SendInvitationView",
    "ShareObjectView",
    "ShareObjectsView",
    "ShareTastesDraftView",
    "SharedUsersMixin",
    "ShowGettingStartedView",
    "UpdateAppPreferencesView",
    "UpdateProfilePreferencesView",
    "UpdateReminderPreferencesView",
    "WishArchiveView",
    "WishClaimToggleView",
    "WishCreateView",
    "WishDeleteView",
    "WishListView",
    "WishPlanView",
    "WishUpdateView",
    "WishlistShareDisableView",
    "WishlistShareRegenerateView",
    "WriteTastesDraftView",
    "add_multiple_child_groups_to_group",
    "add_multiple_persons_to_group",
    "calendar_feed",
    "contact_import_cancel",
    "dismissed_url_for",
    "event_plan_again",
    "expected_recipients_add",
    "expected_recipients_add_group",
    "expected_recipients_remove",
    "expected_recipients_remove_group",
    "expected_recipients_window",
    "gift_plan_dates",
    "global_search",
    "home",
    "ideas_url_for",
    "news_seen",
    "person_gift_history",
    "person_group_gift_history",
    "public_list_cancel",
    "public_list_cancel_promise",
    "public_list_change_offer",
    "public_list_choose",
    "public_list_close",
    "public_list_confirm",
    "public_list_create",
    "public_list_delete",
    "public_list_detail",
    "public_list_edit",
    "public_list_forget_guest",
    "public_list_guest",
    "public_list_item_add",
    "public_list_item_edit",
    "public_list_item_remove",
    "public_list_leave",
    "public_list_mark_bought",
    "public_list_mark_received",
    "public_list_open",
    "public_list_regenerate_link",
    "public_list_reserve",
    "public_list_shared",
    "public_lists",
    "purge_url_for",
    "recent_search_items",
    "recipient_suggestion_accept",
    "recipient_suggestion_dismiss",
    "recipient_suggestion_ideas",
    "recipient_suggestion_purge",
    "recipient_suggestion_restore",
    "recipient_suggestions",
    "recipient_suggestions_dismissed",
    "relation_claim",
    "relation_comment_add",
    "relation_comment_delete",
    "relation_group_gift_contributor_add",
    "relation_group_gift_contributor_amount",
    "relation_group_gift_contributor_remove",
    "relation_group_gift_contributor_toggle_paid",
    "relation_group_gift_mode",
    "relation_group_gift_toggle",
    "relation_quick_action",
    "relation_quick_action_undo",
    "relation_reaction",
    "relation_release",
    "relations_mark_given",
    "remove_person_from_group",
    "reparent_group",
    "repeat_gift_hint",
    "restore_url_for",
    "secret_santa_add_latecomer",
    "secret_santa_attach_confirm",
    "secret_santa_attach_start",
    "secret_santa_close",
    "secret_santa_create",
    "secret_santa_decline",
    "secret_santa_delete",
    "secret_santa_detach",
    "secret_santa_detail",
    "secret_santa_draw",
    "secret_santa_edit",
    "secret_santa_invite",
    "secret_santa_list",
    "secret_santa_note",
    "secret_santa_pairings",
    "secret_santa_participant",
    "secret_santa_participant_add",
    "secret_santa_participant_edit",
    "secret_santa_participant_import",
    "secret_santa_participant_remove",
    "secret_santa_plan_gift",
    "secret_santa_put_back",
    "secret_santa_regenerate_link",
    "secret_santa_rejoin",
    "secret_santa_remove_redraw",
    "secret_santa_remove_repair",
    "secret_santa_send_again",
    "secret_santa_set_delete",
    "secret_santa_set_save",
    "secret_santa_share",
    "secret_santa_show_link",
    "secret_santa_wish_add",
    "secret_santa_wish_delete",
    "set_language",
    "suggestions_url_for",
    "surprise_default_hint",
    "translate_url_safe",
    "update_relation_status",
    "wishlist_guest",
]
