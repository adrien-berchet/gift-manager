from django.conf import settings
from django.conf.urls.static import static
from django.urls import path

from . import views
from .views.bulk_operations import BulkDeleteConfirmationView
from .views.bulk_operations import BulkGiftDayView
from .views.bulk_operations import BulkOccasionView
from .views.bulk_operations import BulkOperationView
from .views.inline_editing import EventInlineUpdateView
from .views.inline_editing import GiftInlineUpdateView
from .views.inline_editing import GiftTagInlineUpdateView
from .views.inline_editing import PersonGroupInlineUpdateView
from .views.inline_editing import PersonInlineUpdateView
from .views.inline_editing import RelationInlineUpdateView

app_name = "gift_manager"

urlpatterns = [
    path("", views.home, name="home"),
    path("news/seen/", views.news_seen, name="news_seen"),
    path("api/search/", views.global_search, name="global_search"),
    path("api/search/recent/", views.recent_search_items, name="recent_search_items"),
    path("help/", views.HelpIndexView.as_view(), name="help_index"),
    path("help/<slug:topic>/", views.HelpTopicView.as_view(), name="help_topic"),
    path(
        "getting-started/hide/",
        views.HideGettingStartedView.as_view(),
        name="getting_started_hide",
    ),
    path(
        "getting-started/show/",
        views.ShowGettingStartedView.as_view(),
        name="getting_started_show",
    ),
    path("profile/", views.ProfileDetailView.as_view(), name="profile_detail"),
    path("profile/tastes/", views.ProfileTastesView.as_view(), name="profile_tastes"),
    path("profile/tastes/draft/", views.WriteTastesDraftView.as_view(), name="tastes_draft_write"),
    path(
        "profile/tastes/draft/share/",
        views.ShareTastesDraftView.as_view(),
        name="tastes_draft_share",
    ),
    path(
        "profile/tastes/draft/delete/",
        views.DeleteTastesDraftView.as_view(),
        name="tastes_draft_delete",
    ),
    path(
        "profile/tastes/reminder/hide/",
        views.HideTastesReminderView.as_view(),
        name="tastes_reminder_hide",
    ),
    path("profile/friends/", views.ProfileFriendsView.as_view(), name="profile_friends"),
    path("profile/reminders/", views.ProfileRemindersView.as_view(), name="profile_reminders"),
    path(
        "profile/preferences/", views.ProfilePreferencesView.as_view(), name="profile_preferences"
    ),
    path("profile/account/", views.ProfileAccountView.as_view(), name="profile_account"),
    path("send-invitation/", views.SendInvitationView.as_view(), name="send_invitation"),
    path(
        "accept-invitation/<uuid:token>/",
        views.AcceptInvitationView.as_view(),
        name="accept_invitation",
    ),
    path(
        "invitation-expired/",
        views.InvitationExpiredView.as_view(),
        name="invitation_expired",
    ),
    path(
        "cancel-invitation/<int:invitation_id>/",
        views.CancelInvitationView.as_view(),
        name="cancel_invitation",
    ),
    path(
        "profile/confirm-remove-friend/<int:friend_id>/",
        views.ConfirmRemoveFriendView.as_view(),
        name="confirm_remove_friend",
    ),
    path(
        "profile/remove-friend/<int:friend_id>/",
        views.RemoveFriendView.as_view(),
        name="remove_friend",
    ),
    path(
        "profile/friends/<int:friend_id>/link/",
        views.FriendLinkPersonView.as_view(),
        name="friend_link_person",
    ),
    path(
        "profile/update-app-preferences/",
        views.UpdateAppPreferencesView.as_view(),
        name="update_app_preferences",
    ),
    path(
        "profile/update-preferences/",
        views.UpdateProfilePreferencesView.as_view(),
        name="update_profile_preferences",
    ),
    path(
        "profile/update-reminder-preferences/",
        views.UpdateReminderPreferencesView.as_view(),
        name="update_reminder_preferences",
    ),
    path(
        "profile/reminder-offer/",
        views.ReminderOfferView.as_view(),
        name="reminder_offer",
    ),
    path(
        "profile/wishlist/",
        views.WishListView.as_view(),
        name="wishlist_list",
    ),
    path(
        "profile/wishlist/add/",
        views.WishCreateView.as_view(),
        name="wish_create",
    ),
    path(
        "profile/wishlist/<uuid:wish_id>/edit/",
        views.WishUpdateView.as_view(),
        name="wish_edit",
    ),
    path(
        "profile/wishlist/<uuid:wish_id>/archive/",
        views.WishArchiveView.as_view(),
        name="wish_archive_toggle",
    ),
    path(
        "profile/wishlist/<uuid:wish_id>/delete/",
        views.WishDeleteView.as_view(),
        name="wish_delete",
    ),
    path(
        "profile/wishlist/share/regenerate/",
        views.WishlistShareRegenerateView.as_view(),
        name="wishlist_share_regenerate",
    ),
    path(
        "profile/wishlist/share/disable/",
        views.WishlistShareDisableView.as_view(),
        name="wishlist_share_disable",
    ),
    path("wishes/share/<str:token>/", views.wishlist_guest, name="wishlist_guest"),
    # Public gift lists: organizer pages
    path(
        "public-lists/",
        views.public_lists,
        name="public_lists",
    ),
    path(
        "public-lists/new/",
        views.public_list_create,
        name="public_list_create",
    ),
    path(
        "public-lists/choose/",
        views.public_list_choose,
        name="public_list_choose",
    ),
    path(
        "public-lists/<uuid:list_id>/",
        views.public_list_detail,
        name="public_list_detail",
    ),
    path(
        "public-lists/<uuid:list_id>/edit/",
        views.public_list_edit,
        name="public_list_edit",
    ),
    path(
        "public-lists/<uuid:list_id>/open/",
        views.public_list_open,
        name="public_list_open",
    ),
    path(
        "public-lists/<uuid:list_id>/close/",
        views.public_list_close,
        name="public_list_close",
    ),
    path(
        "public-lists/<uuid:list_id>/regenerate-link/",
        views.public_list_regenerate_link,
        name="public_list_regenerate_link",
    ),
    path(
        "public-lists/<uuid:list_id>/delete/",
        views.public_list_delete,
        name="public_list_delete",
    ),
    path(
        "public-lists/<uuid:list_id>/leave/",
        views.public_list_leave,
        name="public_list_leave",
    ),
    path(
        "public-lists/<uuid:list_id>/gifts/add/",
        views.public_list_item_add,
        name="public_list_item_add",
    ),
    path(
        "public-lists/<uuid:list_id>/gifts/<uuid:item_id>/edit/",
        views.public_list_item_edit,
        name="public_list_item_edit",
    ),
    path(
        "public-lists/<uuid:list_id>/gifts/<uuid:item_id>/remove/",
        views.public_list_item_remove,
        name="public_list_item_remove",
    ),
    path(
        "public-lists/<uuid:list_id>/reservations/<uuid:reservation_id>/received/",
        views.public_list_mark_received,
        name="public_list_mark_received",
    ),
    path(
        "public-lists/<uuid:list_id>/reservations/<uuid:reservation_id>/cancel/",
        views.public_list_cancel_promise,
        name="public_list_cancel_promise",
    ),
    # Public gift lists: pages of the guests, by secret token and without login
    path(
        "public-lists/l/<str:token>/",
        views.public_list_shared,
        name="public_list_shared",
    ),
    path(
        "public-lists/l/<str:token>/forget-me/",
        views.public_list_forget_guest,
        name="public_list_forget_guest",
    ),
    path(
        "public-lists/l/<str:token>/<uuid:item_id>/",
        views.public_list_reserve,
        name="public_list_reserve",
    ),
    path(
        "public-lists/l/<str:token>/<uuid:item_id>/contribute/",
        views.public_list_reserve,
        {"contributes": True},
        name="public_list_contribute",
    ),
    path(
        "public-lists/g/<str:token>/",
        views.public_list_guest,
        name="public_list_guest",
    ),
    path(
        "public-lists/g/<str:token>/confirm/",
        views.public_list_confirm,
        name="public_list_confirm",
    ),
    path(
        "public-lists/g/<str:token>/<uuid:reservation_id>/change/",
        views.public_list_change_offer,
        name="public_list_change_offer",
    ),
    path(
        "public-lists/g/<str:token>/<uuid:reservation_id>/cancel/",
        views.public_list_cancel,
        name="public_list_cancel",
    ),
    path(
        "public-lists/g/<str:token>/<uuid:reservation_id>/bought/",
        views.public_list_mark_bought,
        name="public_list_mark_bought",
    ),
    # Secret Santa: organizer pages
    path(
        "secret-santa/",
        views.secret_santa_list,
        name="secret_santa_list",
    ),
    path(
        "secret-santa/new/",
        views.secret_santa_create,
        name="secret_santa_create",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/",
        views.secret_santa_detail,
        name="secret_santa_detail",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/edit/",
        views.secret_santa_edit,
        name="secret_santa_edit",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/delete/",
        views.secret_santa_delete,
        name="secret_santa_delete",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/participants/add/",
        views.secret_santa_participant_add,
        name="secret_santa_participant_add",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/participants/import/",
        views.secret_santa_participant_import,
        name="secret_santa_participant_import",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/participants/<uuid:participant_id>/edit/",
        views.secret_santa_participant_edit,
        name="secret_santa_participant_edit",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/participants/<uuid:participant_id>/remove/",
        views.secret_santa_participant_remove,
        name="secret_santa_participant_remove",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/participants/<uuid:participant_id>/send-again/",
        views.secret_santa_send_again,
        name="secret_santa_send_again",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/participants/<uuid:participant_id>/show-link/",
        views.secret_santa_show_link,
        name="secret_santa_show_link",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/participants/<uuid:participant_id>/regenerate-link/",
        views.secret_santa_regenerate_link,
        name="secret_santa_regenerate_link",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/sets/save/",
        views.secret_santa_set_save,
        name="secret_santa_set_save",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/sets/<uuid:set_id>/delete/",
        views.secret_santa_set_delete,
        name="secret_santa_set_delete",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/invite/",
        views.secret_santa_invite,
        name="secret_santa_invite",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/participants/<uuid:participant_id>/put-back/",
        views.secret_santa_put_back,
        name="secret_santa_put_back",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/participants/<uuid:participant_id>/remove-repair/",
        views.secret_santa_remove_repair,
        name="secret_santa_remove_repair",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/participants/<uuid:participant_id>/remove-redraw/",
        views.secret_santa_remove_redraw,
        name="secret_santa_remove_redraw",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/latecomer/",
        views.secret_santa_add_latecomer,
        name="secret_santa_add_latecomer",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/close/",
        views.secret_santa_close,
        name="secret_santa_close",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/draw/",
        views.secret_santa_draw,
        name="secret_santa_draw",
    ),
    path(
        "secret-santa/<uuid:exchange_id>/pairings/",
        views.secret_santa_pairings,
        name="secret_santa_pairings",
    ),
    # Secret Santa: participant pages, by secret token and without login
    path(
        "secret-santa/p/<str:token>/",
        views.secret_santa_participant,
        name="secret_santa_participant",
    ),
    path(
        "secret-santa/p/<str:token>/wishes/add/",
        views.secret_santa_wish_add,
        name="secret_santa_wish_add",
    ),
    path(
        "secret-santa/p/<str:token>/wishes/<uuid:wish_id>/delete/",
        views.secret_santa_wish_delete,
        name="secret_santa_wish_delete",
    ),
    path(
        "secret-santa/p/<str:token>/note/",
        views.secret_santa_note,
        name="secret_santa_note",
    ),
    path(
        "secret-santa/p/<str:token>/decline/",
        views.secret_santa_decline,
        name="secret_santa_decline",
    ),
    path(
        "secret-santa/p/<str:token>/rejoin/",
        views.secret_santa_rejoin,
        name="secret_santa_rejoin",
    ),
    path(
        "secret-santa/p/<str:token>/attach/",
        views.secret_santa_attach_start,
        name="secret_santa_attach_start",
    ),
    path(
        "secret-santa/p/<str:token>/detach/",
        views.secret_santa_detach,
        name="secret_santa_detach",
    ),
    path(
        "secret-santa/p/<str:token>/share/",
        views.secret_santa_share,
        name="secret_santa_share",
    ),
    path(
        "secret-santa/attach/",
        views.secret_santa_attach_confirm,
        name="secret_santa_attach_confirm",
    ),
    path(
        "secret-santa/participations/<uuid:participant_id>/plan/",
        views.secret_santa_plan_gift,
        name="secret_santa_plan_gift",
    ),
    path(
        "secret-santa/stop/<str:token>/",
        views.SecretSantaStopEmailsView.as_view(),
        name="secret_santa_stop_emails",
    ),
    path("capture/", views.CaptureView.as_view(), name="capture"),
    path(
        "profile/received-gifts/",
        views.ReceivedGiftListView.as_view(),
        name="received_gift_list",
    ),
    path(
        "profile/received-gifts/add/",
        views.ReceivedGiftCreateView.as_view(),
        name="received_gift_create",
    ),
    path(
        "profile/received-gifts/<uuid:pk>/",
        views.ReceivedGiftDetailView.as_view(),
        name="received_gift_detail",
    ),
    path(
        "profile/received-gifts/<uuid:pk>/edit/",
        views.ReceivedGiftUpdateView.as_view(),
        name="received_gift_edit",
    ),
    path(
        "profile/received-gifts/<uuid:pk>/delete/",
        views.ReceivedGiftDeleteView.as_view(),
        name="received_gift_delete",
    ),
    path(
        "profile/received-gifts/<uuid:pk>/toggle-fulfills-wish/",
        views.ReceivedGiftToggleFulfillsWishView.as_view(),
        name="received_gift_toggle_fulfills_wish",
    ),
    path(
        "profile/received-gifts/<uuid:pk>/thanked/",
        views.ReceivedGiftThankedView.as_view(),
        name="received_gift_thanked",
    ),
    path(
        "profile/received-gifts/<uuid:pk>/share-reaction/",
        views.ReceivedGiftShareReactionView.as_view(),
        name="received_gift_share_reaction",
    ),
    path(
        "profile/calendar-feed/regenerate/",
        views.RegenerateCalendarFeedView.as_view(),
        name="calendar_feed_regenerate",
    ),
    path(
        "profile/calendar-feed/disable/",
        views.DisableCalendarFeedView.as_view(),
        name="calendar_feed_disable",
    ),
    path("calendar/<str:token>.ics", views.calendar_feed, name="calendar_feed"),
    path(
        "digest/unsubscribe/<str:token>/",
        views.DigestUnsubscribeView.as_view(),
        name="digest_unsubscribe",
    ),
    path("recipients/", views.RecipientListView.as_view(), name="recipients"),
    path("persons/", views.PersonListView.as_view(), name="persons"),
    path("persons/create/", views.PersonCreateView.as_view(), name="person_create"),
    path("persons/import/", views.ContactImportUploadView.as_view(), name="contact_import"),
    path(
        "persons/import/<str:import_id>/",
        views.ContactImportPreviewView.as_view(),
        name="contact_import_preview",
    ),
    path(
        "persons/import/<str:import_id>/cancel/",
        views.contact_import_cancel,
        name="contact_import_cancel",
    ),
    path("persons/<uuid:pk>/", views.PersonDetailView.as_view(), name="person_detail"),
    path("persons/<uuid:pk>/edit/", views.PersonUpdateView.as_view(), name="person_edit"),
    path("persons/<uuid:pk>/delete/", views.PersonDeleteView.as_view(), name="person_delete"),
    path(
        "persons/<uuid:pk>/link/",
        views.PersonLinkAccountView.as_view(),
        name="person_link_account",
    ),
    path(
        "persons/<uuid:pk>/link-suggestion/dismiss/",
        views.PersonDismissLinkSuggestionView.as_view(),
        name="person_dismiss_link_suggestion",
    ),
    path(
        "persons/<uuid:pk>/gift-history/",
        views.person_gift_history,
        name="person_gift_history",
    ),
    path(
        "persons/<uuid:pk>/suggestions/",
        views.recipient_suggestions,
        {"is_person": True},
        name="person_suggestions",
    ),
    path(
        "persons/<uuid:pk>/suggestions/ideas/",
        views.recipient_suggestion_ideas,
        {"is_person": True},
        name="person_suggestion_ideas",
    ),
    path(
        "persons/<uuid:pk>/suggestions/accept/",
        views.recipient_suggestion_accept,
        {"is_person": True},
        name="person_suggestion_accept",
    ),
    path(
        "persons/<uuid:pk>/suggestions/dismiss/",
        views.recipient_suggestion_dismiss,
        {"is_person": True},
        name="person_suggestion_dismiss",
    ),
    path(
        "persons/<uuid:pk>/suggestions/dismissed/",
        views.recipient_suggestions_dismissed,
        {"is_person": True},
        name="person_suggestions_dismissed",
    ),
    path(
        "persons/<uuid:pk>/suggestions/restore/",
        views.recipient_suggestion_restore,
        {"is_person": True},
        name="person_suggestion_restore",
    ),
    path(
        "persons/<uuid:pk>/suggestions/purge/",
        views.recipient_suggestion_purge,
        {"is_person": True},
        name="person_suggestion_purge",
    ),
    path(
        "persons/<uuid:pk>/add_relation/",
        views.PersonRelationCreateView.as_view(),
        name="person_relation_create",
    ),
    path(
        "persons/<uuid:person_id>/wishes/<uuid:wish_id>/claim/",
        views.WishClaimToggleView.as_view(),
        name="wish_claim_toggle",
    ),
    path(
        "persons/<uuid:person_id>/wishes/<uuid:wish_id>/plan/",
        views.WishPlanView.as_view(),
        name="wish_plan",
    ),
    path("person_groups/", views.PersonGroupListView.as_view(), name="person_groups"),
    path(
        "person_groups/<uuid:pk>/gift-history/",
        views.person_group_gift_history,
        name="person_group_gift_history",
    ),
    path(
        "person_groups/<uuid:pk>/suggestions/",
        views.recipient_suggestions,
        {"is_person": False},
        name="person_group_suggestions",
    ),
    path(
        "person_groups/<uuid:pk>/suggestions/ideas/",
        views.recipient_suggestion_ideas,
        {"is_person": False},
        name="person_group_suggestion_ideas",
    ),
    path(
        "person_groups/<uuid:pk>/suggestions/accept/",
        views.recipient_suggestion_accept,
        {"is_person": False},
        name="person_group_suggestion_accept",
    ),
    path(
        "person_groups/<uuid:pk>/suggestions/dismiss/",
        views.recipient_suggestion_dismiss,
        {"is_person": False},
        name="person_group_suggestion_dismiss",
    ),
    path(
        "person_groups/<uuid:pk>/suggestions/dismissed/",
        views.recipient_suggestions_dismissed,
        {"is_person": False},
        name="person_group_suggestions_dismissed",
    ),
    path(
        "person_groups/<uuid:pk>/suggestions/restore/",
        views.recipient_suggestion_restore,
        {"is_person": False},
        name="person_group_suggestion_restore",
    ),
    path(
        "person_groups/<uuid:pk>/suggestions/purge/",
        views.recipient_suggestion_purge,
        {"is_person": False},
        name="person_group_suggestion_purge",
    ),
    path(
        "person_groups/explore/",
        views.PersonGroupExplorerView.as_view(),
        name="person_group_explorer",
    ),
    path(
        "person_groups/explore/<uuid:pk>/",
        views.PersonGroupExplorerView.as_view(),
        name="person_group_explorer_with_group",
    ),
    path(
        "person_groups/create/", views.PersonGroupCreateView.as_view(), name="person_group_create"
    ),
    path(
        "person_groups/<uuid:pk>/",
        views.PersonGroupDetailView.as_view(),
        name="person_group_detail",
    ),
    path(
        "person_groups/<uuid:pk>/edit/",
        views.PersonGroupUpdateView.as_view(),
        name="person_group_edit",
    ),
    path(
        "person_groups/<uuid:pk>/delete/",
        views.PersonGroupDeleteView.as_view(),
        name="person_group_delete",
    ),
    path(
        "person_groups/<uuid:pk>/add_person/",
        views.add_multiple_persons_to_group,
        name="add_person_group_person",
    ),
    path(
        "person_groups/<uuid:pk>/add_child_groups/",
        views.add_multiple_child_groups_to_group,
        name="add_child_groups_to_group",
    ),
    path(
        "person_groups/<uuid:pk>/add_relation/",
        views.PersonGroupRelationCreateView.as_view(),
        name="person_group_relation_create",
    ),
    path(
        "person_groups/<uuid:pk>/remove_person/<uuid:person_id>/",
        views.remove_person_from_group,
        name="remove_person_group_person",
    ),
    path(
        "api/person_groups/reparent/",
        views.reparent_group,
        name="api_reparent_group",
    ),
    path("gifts/", views.GiftListView.as_view(), name="gifts"),
    path("gifts/create/", views.GiftCreateView.as_view(), name="gift_create"),
    path("gifts/<uuid:pk>/", views.GiftDetailView.as_view(), name="gift_detail"),
    path("gifts/<uuid:pk>/edit/", views.GiftUpdateView.as_view(), name="gift_edit"),
    path("gifts/<uuid:pk>/delete/", views.GiftDeleteView.as_view(), name="gift_delete"),
    path(
        "gifts/<uuid:pk>/add_relation/",
        views.GiftRelationCreateView.as_view(),
        name="gift_relation_create",
    ),
    path("gift-tags/", views.GiftTagExplorerView.as_view(), name="gift_tag_explorer"),
    path(
        "gift-tags/<uuid:pk>/",
        views.GiftTagExplorerView.as_view(),
        name="gift_tag_explorer_with_tag",
    ),
    path("gift-tag/create/", views.GiftTagCreateView.as_view(), name="gift_tag_create"),
    path("gift-tag/<uuid:pk>/", views.GiftTagDetailView.as_view(), name="gift_tag_detail"),
    path("gift-tag/<uuid:pk>/edit", views.GiftTagUpdateView.as_view(), name="gift_tag_edit"),
    path("gift-tag/<uuid:pk>/delete", views.GiftTagDeleteView.as_view(), name="gift_tag_delete"),
    path(
        "relations/",
        views.RelationListView.as_view(),
        name="relations",
    ),
    path(
        "relations/advanced/",
        views.RelationAdvancedListView.as_view(),
        name="relation_advanced_list",
    ),
    path(
        "relations/create/",
        views.RelationCreateView.as_view(),
        name="relation_create",
    ),
    path(
        "relations/repeat-gift-hint/",
        views.repeat_gift_hint,
        name="repeat_gift_hint",
    ),
    path("relations/dates/", views.gift_plan_dates, name="gift_plan_dates"),
    path("relations/mark-given/", views.relations_mark_given, name="relations_mark_given"),
    path(
        "relations/quick-action/undo/",
        views.relation_quick_action_undo,
        name="relation_quick_action_undo",
    ),
    path(
        "relations/surprise-default/",
        views.surprise_default_hint,
        name="surprise_default_hint",
    ),
    path(
        "relations/<uuid:pk>/",
        views.RelationDetailView.as_view(),
        name="relation_detail",
    ),
    path(
        "relations/<uuid:pk>/reveal/",
        views.RelationRevealView.as_view(),
        name="relation_reveal",
    ),
    path(
        "relations/<uuid:pk>/edit/",
        views.RelationUpdateView.as_view(),
        name="relation_edit",
    ),
    path(
        "relations/<uuid:pk>/quick-action/",
        views.relation_quick_action,
        name="relation_quick_action",
    ),
    path("relations/<uuid:pk>/claim/", views.relation_claim, name="relation_claim"),
    path("relations/<uuid:pk>/release/", views.relation_release, name="relation_release"),
    path(
        "relations/<uuid:pk>/comments/",
        views.relation_comment_add,
        name="relation_comment_add",
    ),
    path(
        "relations/<uuid:pk>/comments/<int:comment_id>/delete/",
        views.relation_comment_delete,
        name="relation_comment_delete",
    ),
    path(
        "relations/<uuid:pk>/group-gift/toggle/",
        views.relation_group_gift_toggle,
        name="relation_group_gift_toggle",
    ),
    path(
        "relations/<uuid:pk>/group-gift/mode/",
        views.relation_group_gift_mode,
        name="relation_group_gift_mode",
    ),
    path(
        "relations/<uuid:pk>/group-gift/contributors/add/",
        views.relation_group_gift_contributor_add,
        name="relation_group_gift_contributor_add",
    ),
    path(
        "relations/<uuid:pk>/group-gift/contributors/<int:contribution_id>/remove/",
        views.relation_group_gift_contributor_remove,
        name="relation_group_gift_contributor_remove",
    ),
    path(
        "relations/<uuid:pk>/group-gift/contributors/<int:contribution_id>/toggle-paid/",
        views.relation_group_gift_contributor_toggle_paid,
        name="relation_group_gift_contributor_toggle_paid",
    ),
    path(
        "relations/<uuid:pk>/group-gift/contributors/<int:contribution_id>/amount/",
        views.relation_group_gift_contributor_amount,
        name="relation_group_gift_contributor_amount",
    ),
    path(
        "relations/<uuid:pk>/reaction/",
        views.relation_reaction,
        name="relation_reaction",
    ),
    path(
        "relations/<uuid:pk>/delete/",
        views.RelationDeleteView.as_view(),
        name="relation_delete",
    ),
    path("events/", views.EventListView.as_view(), name="events"),
    path("events/create/", views.EventCreateView.as_view(), name="event_create"),
    path("events/<uuid:pk>/", views.EventDetailView.as_view(), name="event_detail"),
    path(
        "events/<uuid:pk>/plan-again/",
        views.event_plan_again,
        name="event_plan_again",
    ),
    path(
        "events/<uuid:pk>/expected-recipients/add/",
        views.expected_recipients_add,
        name="event_expected_recipients_add",
    ),
    path(
        "events/<uuid:pk>/expected-recipients/add-group/",
        views.expected_recipients_add_group,
        name="event_expected_recipients_add_group",
    ),
    path(
        "events/<uuid:pk>/expected-recipients/<uuid:person_id>/remove/",
        views.expected_recipients_remove,
        name="event_expected_recipients_remove",
    ),
    path(
        "events/<uuid:pk>/expected-recipients/groups/<uuid:group_id>/remove/",
        views.expected_recipients_remove_group,
        name="event_expected_recipients_remove_group",
    ),
    path(
        "events/<uuid:pk>/expected-recipients/window/",
        views.expected_recipients_window,
        name="event_expected_recipients_window",
    ),
    path("events/<uuid:pk>/edit/", views.EventUpdateView.as_view(), name="event_edit"),
    path("events/<uuid:pk>/delete/", views.EventDeleteView.as_view(), name="event_delete"),
    path("relation_statuses/", views.RelationStatusListView.as_view(), name="relation_statuses"),
    path(
        "relation_statuses/<int:pk>/",
        views.RelationStatusDetailView.as_view(),
        name="relation_status_detail",
    ),
    path("relation_status_update/", views.update_relation_status, name="relation_status_update"),
    path("share/", views.ShareObjectsView.as_view(), name="share_objects"),
    path(
        "share/<slug:entity_type>/<uuid:pk>/",
        views.ShareObjectView.as_view(),
        name="share_object",
    ),
    # Inline editing endpoints
    path(
        "api/persons/<uuid:pk>/inline-update/",
        PersonInlineUpdateView.as_view(),
        name="person_inline_update",
    ),
    path(
        "api/gifts/<uuid:pk>/inline-update/",
        GiftInlineUpdateView.as_view(),
        name="gift_inline_update",
    ),
    path(
        "api/events/<uuid:pk>/inline-update/",
        EventInlineUpdateView.as_view(),
        name="event_inline_update",
    ),
    path(
        "api/person-groups/<uuid:pk>/inline-update/",
        PersonGroupInlineUpdateView.as_view(),
        name="person_group_inline_update",
    ),
    path(
        "api/gift-tags/<uuid:pk>/inline-update/",
        GiftTagInlineUpdateView.as_view(),
        name="gift_tag_inline_update",
    ),
    path(
        "api/relations/<uuid:pk>/inline-update/",
        RelationInlineUpdateView.as_view(),
        name="relation_inline_update",
    ),
    # Bulk operations endpoints
    path("relations/bulk/gift-day/", BulkGiftDayView.as_view(), name="bulk_gift_day"),
    path("relations/bulk/occasion/", BulkOccasionView.as_view(), name="bulk_occasion"),
    path("api/bulk-operations/", BulkOperationView.as_view(), name="bulk_operations"),
    path(
        "api/bulk-delete-confirmation/",
        BulkDeleteConfirmationView.as_view(),
        name="bulk_delete_confirmation",
    ),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
