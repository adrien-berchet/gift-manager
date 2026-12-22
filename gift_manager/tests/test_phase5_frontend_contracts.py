"""Static frontend contract tests for Phase 5 UX fixes."""

import re
import shutil
import subprocess
from pathlib import Path

from django.template.loader import render_to_string
from django.utils.translation import override

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_ROOT = PROJECT_ROOT / "gift_manager/templates/gift_manager"
STATIC_ROOT = PROJECT_ROOT / "gift_manager/static/gift_manager"
NODE_BIN = shutil.which("node")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def css_block(styles: str, selector: str) -> str:
    start = styles.index(f"\n{selector} {{")
    block_start = styles.index("{", start)
    block_end = styles.index("}", block_start)
    return styles[block_start:block_end]


def test_htmx_forms_use_trigger_contract_without_inline_success_handler():
    base = read(STATIC_ROOT / "js/app-shell.js")
    offcanvas = read(TEMPLATE_ROOT / "includes/offcanvas_base.html")
    partials = [
        TEMPLATE_ROOT / "includes/form_partial.html",
        TEMPLATE_ROOT / "includes/person_form_partial.html",
        TEMPLATE_ROOT / "includes/gift_form_partial.html",
        TEMPLATE_ROOT / "includes/event_form_partial.html",
        TEMPLATE_ROOT / "includes/relation_form_partial.html",
        TEMPLATE_ROOT / "includes/person_group_form_partial.html",
        TEMPLATE_ROOT / "includes/gift_tag_form_partial.html",
    ]

    assert "htmx:beforeSwap" in base
    assert "xhr.status === 400 || xhr.status === 422" in base
    assert "showNotification('Changes saved successfully'" not in base
    assert "parseHxTriggerEvents" in base
    assert "dispatchManagedFormTriggerFallback" in base
    assert "offcanvas:close" in base
    assert "list:update" in base
    assert "escapeNotificationHtml(message)" in base
    assert "function loadFormInPanel" in base
    assert "loadFormInPanel(editUrl, target)" in base
    assert "loadFormInPanel(createUrl, 'editPanel')" in base
    assert "offcanvas.classList.add('is-saving')" in offcanvas
    assert "showOffcanvasLoading(panelId);" not in offcanvas

    for partial in partials:
        content = read(partial)
        assert "data-form-type=" in content
        assert "hx-on::after-request" not in content

    relation_form = read(TEMPLATE_ROOT / "includes/relation_form_partial.html")
    assert 'hx-trigger="submit"' in relation_form
    assert 'hx-target="this"' in relation_form
    assert 'hx-swap="outerHTML"' in relation_form
    assert 'hx-target="#offcanvasContent"' not in relation_form


def test_unsaved_changes_use_central_panel_safe_flow():
    unsaved_changes = read(STATIC_ROOT / "js/unsaved-changes.js")
    form_initializer = read(STATIC_ROOT / "js/form-initializer.js")
    offcanvas = read(TEMPLATE_ROOT / "includes/offcanvas_base.html")
    translations = read(TEMPLATE_ROOT / "includes/unsaved_changes_translations.html")
    styles = read(STATIC_ROOT / "css/unsaved-changes.css")

    assert "window.unsavedChangesTranslations" in translations
    assert "{% trans " in translations
    assert 'include "gift_manager/includes/unsaved_changes_translations.html"' in offcanvas
    assert offcanvas.index("unsaved_changes_translations.html") < offcanvas.index(
        "unsaved-changes.js"
    )
    assert "window.unsavedChangesTranslations || {}" in unsaved_changes
    assert "...translatedMessages" in unsaved_changes
    assert "function escapeHtml" in unsaved_changes
    assert "escapeHtml(CONFIG.messages.modalTitle)" in unsaved_changes
    assert "escapeHtml(CONFIG.messages.statusText)" in unsaved_changes
    assert "requestSubmit" in unsaved_changes
    assert ".submit()" not in unsaved_changes
    assert "confirm(" not in unsaved_changes
    assert "confirm(" not in form_initializer
    assert "hide.bs.offcanvas" in unsaved_changes
    assert "htmx:afterRequest" in unsaved_changes
    assert "event.detail?.successful" in unsaved_changes
    assert "clearForm(form);" in unsaved_changes
    assert "confirmPanelReplacement" in unsaved_changes
    assert "pendingBaselines" in unsaved_changes
    assert "checkForChanges(form);" in unsaved_changes
    assert "event.button !== 0" in unsaved_changes
    assert "permission-select" in unsaved_changes
    assert "confirmPanelReplacement(target" in read(STATIC_ROOT / "js/app-shell.js")
    assert 'new Event("change", { bubbles: true })' in form_initializer

    assert "unsaved-changes-badge" in styles
    assert "unsaved-changes-status" in styles
    assert "field-group-unsaved" in styles
    assert "save-indicator" not in styles
    assert "unsaved-actions" not in styles
    assert "pulse" not in styles


def test_unsaved_changes_translations_render_for_french_locale():
    with override("fr"):
        rendered = render_to_string("gift_manager/includes/unsaved_changes_translations.html")

    assert "window.unsavedChangesTranslations" in rendered
    assert "Modifications non sauvegardées" in rendered
    assert "Abandonner les modifications" in rendered
    assert "Continuer la modification" in rendered
    assert "Ce champ a été modifié" in rendered
    assert "Keep editing" not in rendered
    assert "Discard changes" not in rendered


def test_status_updates_use_shared_helper_and_revert_contract():
    grid_utils = read(STATIC_ROOT / "js/grid-utils.js")
    status_templates = [
        TEMPLATE_ROOT / "relation_list.html",
        TEMPLATE_ROOT / "person_group_detail.html",
    ]
    unified_detail_templates = [
        TEMPLATE_ROOT / "gift_detail.html",
        TEMPLATE_ROOT / "person_detail.html",
        TEMPLATE_ROOT / "event_detail.html",
        TEMPLATE_ROOT / "relation_detail.html",
    ]

    assert "async function updateStatusSelect" in grid_utils
    assert "select.value = previousValue" in grid_utils
    assert "if (!response.ok)" in grid_utils
    assert "document.dispatchEvent(new CustomEvent('list:update'))" in grid_utils
    assert 'data-current-value="${escapeAttribute(currentValue)}"' in grid_utils

    for template in status_templates:
        content = read(template)
        assert "GridUtils.updateStatusSelect(e.target)" in content
        assert "fetch(updateUrl" not in content

    for template in unified_detail_templates:
        content = read(template)
        assert "GridUtils.updateStatusSelect(e.target)" not in content
        assert "includes/" in content
        assert "full_page_detail=True" in content


def test_bulk_relation_status_updates_are_scoped_and_refresh_lists():
    relation_list = read(TEMPLATE_ROOT / "relation_list.html")
    bulk_operations = read(STATIC_ROOT / "js/bulk-operations.js")
    bulk_styles = read(STATIC_ROOT / "css/bulk-operations.css")

    assert "enableBulkStatus: true" in relation_list
    assert "statusOptions: relationStatusOptions" in relation_list
    assert "bulkStatusLabels" in relation_list

    assert "bulk_update_status" in bulk_operations
    assert 'this.state.currentEntityType !== "relation"' in bulk_operations
    assert "handleBulkUpdateStatus(selectedIds)" in bulk_operations
    assert "this.triggerListUpdate();" in bulk_operations
    assert "result.permission_denied" in bulk_operations
    assert "result.failed" in bulk_operations

    assert ".bulk-status-action" in bulk_styles
    assert ".bulk-status-select" in bulk_styles


def test_comment_columns_wrap_in_list_views():
    grid_utils = read(STATIC_ROOT / "js/grid-utils.js")
    theme_styles = read(STATIC_ROOT / "css/theme.css")
    fallback_template = read(TEMPLATE_ROOT / "fallback/list_fallback.html")
    fallback_styles = read(STATIC_ROOT / "css/fallback-mode.css")
    comment_templates = [
        TEMPLATE_ROOT / "gift_list.html",
        TEMPLATE_ROOT / "event_list.html",
        TEMPLATE_ROOT / "relation_list.html",
        TEMPLATE_ROOT / "gift_tag_detail.html",
        TEMPLATE_ROOT / "relation_status_detail.html",
        TEMPLATE_ROOT / "person_group_detail.html",
    ]

    assert "function applyColumnDataAttributes" in grid_utils
    assert "cell.setAttribute('data-column-id', column.id)" in grid_utils
    assert "applyColumnDataAttributes(container, columns)" in grid_utils

    for template in comment_templates:
        assert "id: 'comment'" in read(template)

    assert '.gridjs-td[data-column-id="comment"]' in theme_styles
    assert "white-space: normal;" in theme_styles
    assert "overflow-wrap: anywhere;" in theme_styles
    assert "max-width: clamp(12rem, 28vw, 26rem);" in theme_styles

    assert 'data-column-field="{{ column.field }}"' in fallback_template
    assert '.fallback-table td[data-column-field="comment"]' in fallback_styles
    assert "overflow-wrap: anywhere;" in fallback_styles


def test_group_detail_tables_reserve_action_columns_and_refresh_contextual_creates():
    content = read(TEMPLATE_ROOT / "person_group_detail.html")
    controller = read(STATIC_ROOT / "js/person-group-detail.js")

    assert "href=\"{% url 'gift_manager:person_create' %}?group={{ group.group_id }}\"" in content
    assert 'data-action="create"' in content
    assert "data-group-detail-create" in content
    assert "data-person-group-detail" in content
    assert 'data-group-detail-edit-panel-id="editPanel"' in content
    assert "data-group-detail-tabs" in content
    assert content.count("data-group-detail-grid") == 4
    assert "{% static 'gift_manager/js/person-group-detail.js' %}" in content
    assert "function applyGroupDetailColumnWidths" not in content
    assert 'document.addEventListener("list:update"' in controller
    # Changes refresh the tabs section in place (reloading only if that refresh fails)
    assert "data-group-detail-section" in content
    assert 'SECTION_SELECTOR = "[data-group-detail-section]"' in controller
    assert "section.replaceWith(newSection)" in controller

    assert "@media (min-width: 577px) and (max-width: 1200px)" in content
    assert "#main-content" in content
    assert "max-width: none" in content
    assert "clamp(var(--space-3, 0.75rem), 2vw, var(--space-6, 1.5rem))" in content

    assert content.count("id: 'actions'") == 4
    assert "width: 'var(--group-detail-actions-width, 1%)'" not in content
    assert "table-layout: auto" not in content
    assert "--group-detail-actions-width" in content
    assert "table-layout: fixed" in content
    assert "applyGroupDetailColumnWidths" in controller
    assert 'document.createElement("colgroup")' in controller
    assert 'document.createElement("col")' in controller
    assert 'header.style.removeProperty("width")' in controller
    assert "column.style.width = `${actionWidth}px`" in controller
    assert "const adaptiveColumnWidth" in controller
    assert "column.style.width = adaptiveColumnWidth" in controller
    assert "const minimumAdaptiveColumnWidth = 6 * rootFontSize" in controller
    assert "--group-detail-min-column-width" in controller
    assert "--group-detail-min-table-width" in content
    assert "--group-detail-min-table-width" in controller
    assert "min-width: max(" in content
    assert "measureGroupDetailActionsWidth" in controller
    assert "MutationObserver" in controller
    assert "shown.bs.tab" in controller
    assert "grid:refreshed" in controller
    assert "document.fonts.ready" in controller
    assert "max-width: 2.5rem" in content
    assert "max-height: 2.5rem" in content
    assert "padding: 0" in content
    assert "font-size: var(--text-sm)" in content
    assert "@media (max-width: 991.98px)" in content
    assert "@media (max-width: 767.98px)" in content
    assert "@media (max-width: 576px)" in content
    assert "#shares-grid .gridjs-td[data-label]::before" in content
    assert "#groupTabContent .gridjs-td[data-label]::before" in content
    assert "display: none" in content
    assert "content: none" in content
    assert "var(--group-detail-actions-width, 14rem)" in content
    assert "position: sticky" not in content
    assert "padding-right: var(--space-1, 0.25rem)" in content
    assert "padding-left: var(--space-1, 0.25rem)" in content
    assert "margin-right: auto" in content
    assert "margin-left: auto" in content
    assert "opacity: 1" in content
    assert "width: '18%'" not in content
    assert "width: '17%'" not in content
    assert "width: '150px'" not in content
    assert "width: '180px'" not in content


def test_share_page_uses_bootstrap5_and_accessible_collapse_controls():
    content = read(TEMPLATE_ROOT / "share_objects.html")

    assert "form-check-input" in content
    assert "form-check-label" in content
    assert "form-check form-switch" in content
    assert "badge text-bg-info" in content
    assert 'data-bs-toggle="collapse"' in content
    assert 'aria-controls="collapsePersons"' in content
    assert "document.addEventListener('DOMContentLoaded'" in content
    assert 'id="share-button"' in content
    assert 'id="share-button" disabled' not in content
    assert "shareButton.disabled = true;" in content
    assert "$(" not in content

    for legacy_class in [
        "custom-control",
        "custom-checkbox",
        "custom-control-input",
        "custom-control-label",
        "badge badge-info",
        "ml-2",
    ]:
        assert legacy_class not in content


def test_filter_panel_aria_state_is_rendered_and_synchronized():
    template = read(TEMPLATE_ROOT / "includes/filter_panel.html")
    visible_search_template = read(TEMPLATE_ROOT / "includes/list_search_control.html")
    script = read(STATIC_ROOT / "js/filter-panel.js")
    dynamic_filters = read(STATIC_ROOT / "js/dynamic-filters.js")
    main_styles = read(STATIC_ROOT / "css/main.css")

    assert 'aria-expanded="false"' in template
    assert 'aria-controls="{{ grid_id }}-filter-content"' in template
    assert 'id="toggle-selection-{{ grid_id }}"' in template
    assert "filter-selection-section" in template
    assert 'for="{{ grid_id }}-search"' in visible_search_template
    assert 'id="{{ grid_id }}-search"' in visible_search_template
    assert 'aria-pressed="false"' in template
    assert 'aria-pressed="true"' in template

    assert "syncFilterExpanded" in script
    assert "const isInAdvancedTools" in script
    assert "syncFilterExpanded(isInAdvancedTools)" in script
    assert "const controlRoot = listTools || filterPanel || filterContent;" in script
    assert "filterToggle.setAttribute('aria-expanded'" in script
    assert "multiSortToggle.setAttribute('aria-pressed'" in script
    assert "btn.setAttribute('aria-pressed'" in script
    assert "searchableIndices: getSearchableColumnIndices(columns)" in dynamic_filters
    assert "function matchesSearchTerm" in dynamic_filters
    assert "applyFilters(grid, originalData, filterState);" in dynamic_filters
    assert ".advanced-list-tools .filter-toggle-btn" in main_styles
    assert ".advanced-list-tools .filter-content.expanded" in main_styles
    assert ".advanced-list-tools .filter-selection-section" in main_styles
    assert "grid-template-columns: auto auto minmax(120px, 1fr);" in main_styles


def test_base_renders_skip_link_and_static_live_region():
    content = read(TEMPLATE_ROOT / "base.html")
    accessibility_styles = read(STATIC_ROOT / "css/accessibility.css")
    accessibility_script = read(STATIC_ROOT / "js/accessibility.js")

    assert 'class="skip-link" href="#main-content"' in content
    assert 'id="sr-live-region"' in content
    assert 'aria-live="polite"' in content
    assert '<main class="container mt-4" id="main-content" tabindex="-1">' in content
    assert "[tabindex]:focus:not(.offcanvas):not(.modal)" in accessibility_styles
    assert "#main-content:focus,\n#main-content:focus-visible" in accessibility_styles
    assert "#main-content.skip-link-focus-visible:focus" in accessibility_styles
    assert "setupSkipLinkFocusTarget()" in accessibility_script
    assert "skip-link-focus-visible" in accessibility_script


def test_root_scrollbar_gutter_prevents_main_content_shift():
    theme_styles = read(STATIC_ROOT / "css/theme.css")
    html_styles = css_block(theme_styles, "html")

    assert "scrollbar-gutter: stable;" in html_styles
    assert "@supports not (scrollbar-gutter: stable)" in theme_styles
    assert "overflow-y: scroll;" in theme_styles


def test_runtime_compatibility_mode_banner_is_removed_from_app_shell():
    base = read(TEMPLATE_ROOT / "base.html")
    fallback_base = read(TEMPLATE_ROOT / "fallback/base_fallback.html")
    fallback_styles = read(STATIC_ROOT / "css/fallback-mode.css")

    assert not (STATIC_ROOT / "progressive-enhancement.js").exists()
    assert not (STATIC_ROOT / "css/progressive-enhancement.css").exists()
    assert "progressive-enhancement.js" not in base
    assert "progressive-enhancement.js" not in fallback_base
    assert "css/progressive-enhancement.css" not in base
    assert "css/progressive-enhancement.css" not in fallback_base
    assert "css/fallback-mode.css" not in base
    assert "css/fallback-mode.css" in fallback_base
    assert "Enhanced features temporarily unavailable" not in base
    assert "fallback-message" not in fallback_styles
    assert "ajax-disabled" not in fallback_styles
    assert "css3-disabled" not in fallback_styles
    assert "loading-states-disabled" not in fallback_styles


def test_group_tree_has_keyboard_and_touch_move_workflow():
    content = read(TEMPLATE_ROOT / "includes/person_group_management_grid.html") + read(
        TEMPLATE_ROOT / "includes/person_group_management_grid_script.html"
    )

    assert "tree-move-btn" in content
    assert "groupMoveModal" in content
    assert "group-move-parent" in content
    assert "groupMoveForm.addEventListener('submit'" in content
    assert "validMoveTargets" in content
    assert "await reparentGroup(sourceGroupId, parentIds)" in content


def test_global_search_combobox_and_stale_response_contract():
    content = read(TEMPLATE_ROOT / "base.html")
    script = read(STATIC_ROOT / "js/global-search.js")

    assert 'role="combobox"' in content
    assert 'role="listbox"' in content
    assert 'aria-activedescendant=""' in content
    assert "new AbortController()" in script
    assert "searchRequestId" in script
    assert "requestId !== searchRequestId" in script
    assert "safeIconClass" in script
    assert "safeSearchUrl" in script


def test_global_search_recent_items_and_create_actions_contract():
    content = read(TEMPLATE_ROOT / "base.html")
    script = read(STATIC_ROOT / "js/global-search.js")

    for url_key in ("giftCreate", "personCreate", "eventCreate"):
        assert f"{url_key}: '{{% url" in content
    assert "gift_plan: i18n.giftPlans" in script
    assert "localStorage" in script
    # Recent items are scoped per user so shared browsers do not leak them across accounts.
    assert "userId: {% if user.is_authenticated %}{{ user.pk }}" in content
    assert "recentSearchItems.${config.userId}" in script
    assert "renderCreateActions(query)" in script
    # Create links keep going through the sanitiser and the offcanvas create pattern.
    assert 'data-action="create"' in script
    assert "safeSearchUrl(`${action.url}?name=${encodeURIComponent(query)}`)" in script


def test_global_search_modal_fits_the_visible_area_on_phones():
    script = read(STATIC_ROOT / "js/global-search.js")
    styles = read(STATIC_ROOT / "css/base-layout.css")

    # The visible area (above the on-screen keyboard) is tracked through the visual viewport.
    assert "window.visualViewport" in script
    assert "--search-viewport-height" in script
    assert "--search-viewport-top" in script
    # The generic "keyboard-visible" 50vh cap of mobile-responsive.css must not clip the results.
    assert ".search-modal .modal-dialog.keyboard-visible .modal-body" in styles
    assert "var(--search-viewport-height, 100dvh)" in styles


def test_base_template_delegates_behaviour_to_static_scripts():
    content = read(TEMPLATE_ROOT / "base.html")

    for script in ("core-utils", "app-bootstrap", "theme-toggle", "global-search", "app-shell"):
        assert f"{{% static 'gift_manager/js/{script}.js' %}}" in content
        assert (STATIC_ROOT / f"js/{script}.js").exists()
    assert "{% static 'gift_manager/css/base-layout.css' %}" in content
    assert "window.GiftManager = {" in content
    # Only small bootstrap snippets may stay inline; the behaviour lives in static files.
    assert "function getCookie" not in content
    assert "window.showNotification" not in content
    assert content.count("<script>") <= 3
    assert (
        content.index("js/core-utils.js")
        < content.index("js/app-bootstrap.js")
        < content.index("js/app-shell.js")
    )


def test_gift_plan_set_date_uses_detached_picker_and_quick_action_refresh_contract():
    template = read(TEMPLATE_ROOT / "includes/gift_plan_card.html")
    script = read(STATIC_ROOT / "js/gift-plan-quick-actions.js")
    main_styles = read(STATIC_ROOT / "css/main.css")
    styles = read(STATIC_ROOT / "css/gift-plan-workspace.css")

    assert "data-gift-plan-date-picker-button" in template
    assert "data-gift-plan-planning-button" in template
    assert "data-gift-plan-event-options" in template
    assert "card.has_missing_event" in template
    assert "gift-plan-missing-data-badge" in template
    assert 'type="date"' not in template
    assert "gift-plan-date-action-input" not in template
    assert "gift-plan-quick-actions.js" in read(TEMPLATE_ROOT / "home.html")
    relation_list = read(TEMPLATE_ROOT / "relation_list.html")
    assert "gift-plan-quick-actions.js" in relation_list
    assert "window.htmx.process(nextWorkspace)" in relation_list
    assert relation_list.index("window.htmx.process(nextWorkspace)") < relation_list.index(
        "gift-plan-workspace:refreshed"
    )

    assert 'activeInput.type = "text"' in script
    assert "appendTo: document.body" in script
    assert "positionElement: button" in script
    assert "disableMobile: true" in script
    assert 'formData.set("action"' in script
    assert 'formData.set("due_date"' in script
    assert '"HX-Request": "true"' in script
    assert '"X-CSRFToken": getCsrfToken(form)' in script
    assert "dispatchHxTriggerEvents(response)" in script
    assert script.index("closePicker();\n                dispatchHxTriggerEvents(response)") > -1
    assert "activePickerScrollPosition" in script
    assert "rememberScrollPosition(activePickerScrollPosition)" in script
    assert "rememberScrollPosition()" in script
    assert "finishPendingScrollRestore()" in script
    assert 'behavior: "instant"' in script
    restore_start = script.index("function restorePendingScrollPosition()")
    restore_end = script.index("function finishPendingScrollRestore()", restore_start)
    restore_body = script[restore_start:restore_end]
    assert restore_body.index("scrollToPosition(scrollPosition)") < restore_body.index(
        "window.requestAnimationFrame"
    )
    submit_start = script.index("function submitDate(")
    submit_end = script.index("function buildPlanningRequestBody(", submit_start)
    submit_body = script[submit_start:submit_end]
    assert (
        submit_body.index("rememberScrollPosition(activePickerScrollPosition)")
        < (submit_body.index("restorePendingScrollPosition()"))
        < submit_body.index("fetch(url")
    )
    assert 'document.addEventListener("list:update", closeQuickActionControls)' in script
    assert 'document.body.addEventListener("htmx:afterSwap"' in script
    assert "createPlanningPanel" in script
    assert "gift-plan-plan-popover" in script
    assert 'formData.set("action", (actionInput && actionInput.value) || "plan")' in script
    assert 'formData.set("event"' in script
    assert "[data-gift-plan-planning-button]" in script
    assert "showPicker" not in script

    assert ".gift-plan-date-picker-source" in styles
    assert "position: fixed;" in styles
    assert ".gift-plan-quick-date-picker" in styles
    assert ".gift-plan-plan-popover" in styles
    assert ".gift-plan-missing-data-badge" in styles
    assert ".gift-plan-status--given" in main_styles
    assert ".gift-plan-due-badge--completed" in main_styles
    assert ".gift-plan-due-badge--due_soon" in main_styles
    assert ".gift-plan-due-badge--overdue" in main_styles
    assert ".gift-plan-card--needs_details .gift-plan-due-badge--no_date" in styles
    assert ".gift-plan-card-actions .btn-primary" in styles
    assert ".gift-plan-card-actions .btn-outline-primary" in styles
    assert ".gift-plan-card-actions .btn-success" in styles
    assert ".gift-plan-card-actions .btn-outline-secondary" in styles
    assert (
        ".gift-plan-quick-action-form,\n.gift-plan-date-action-form,\n.gift-plan-planning-action-form"
        in styles
    )
    assert "background-color: var(--color-success-light)" in main_styles
    assert "background-color: var(--color-warning-light)" in main_styles

    action_palette_styles = css_block(styles, ".gift-plan-card-actions")
    dark_action_palette_styles = css_block(styles, '[data-theme="dark"] .gift-plan-card-actions')
    action_button_styles = css_block(styles, ".gift-plan-card-actions .btn")
    primary_button_styles = css_block(styles, ".gift-plan-card-actions .btn-primary")
    primary_soft_button_styles = css_block(styles, ".gift-plan-card-actions .btn-outline-primary")
    secondary_button_styles = css_block(styles, ".gift-plan-card-actions .btn-outline-secondary")
    missing_badge_styles = css_block(styles, ".gift-plan-missing-data-badge")
    missing_row_marker_styles = css_block(
        styles,
        "#relation-grid .gridjs-tr.gift-plan-grid-row--missing-data td.gridjs-td:first-child",
    )
    assert "--gift-plan-action-primary-bg: #4338ca" in action_palette_styles
    assert "--gift-plan-action-primary-soft-bg: #eef2ff" in action_palette_styles
    assert "--gift-plan-action-success-bg: #047857" in action_palette_styles
    assert "--gift-plan-action-secondary-bg: #e2e8f0" in action_palette_styles
    assert "--gift-plan-action-disabled-bg: #f8fafc" in action_palette_styles
    assert "--gift-plan-action-primary-bg: #4f46e5" in dark_action_palette_styles
    assert "--gift-plan-action-primary-soft-bg: #312e81" in dark_action_palette_styles
    assert "--gift-plan-action-secondary-bg: #334155" in dark_action_palette_styles
    assert "--gift-plan-action-disabled-bg: #0f172a" in dark_action_palette_styles
    assert "display: inline-flex" in action_button_styles
    assert "min-height: 1.75rem" in action_button_styles
    assert "border-width: 1px" in action_button_styles
    assert "font-weight: 700" in action_button_styles
    assert "white-space: nowrap" in action_button_styles
    assert "background-color: var(--gift-plan-action-primary-bg)" in primary_button_styles
    assert "background-color: var(--gift-plan-action-primary-soft-bg)" in primary_soft_button_styles
    assert "color: var(--gift-plan-action-primary-soft-text)" in primary_soft_button_styles
    assert "background-color: var(--gift-plan-action-secondary-bg)" in secondary_button_styles
    assert "color: var(--gift-plan-action-secondary-text)" in secondary_button_styles
    assert "background-color: var(--color-danger-light)" in missing_badge_styles
    assert "color: var(--color-danger-text)" in missing_badge_styles
    assert "rgba(239, 68, 68, 0.35)" in missing_badge_styles
    assert "var(--color-danger)" in missing_row_marker_styles


def test_delete_confirmation_uses_a_single_shared_flow():
    shell = read(STATIC_ROOT / "js/app-shell.js")
    touch = read(STATIC_ROOT / "js/touch-gestures.js")
    detail = read(STATIC_ROOT / "js/detail-views.js")

    # One implementation owns loading, wiring, errors and reset
    assert "window.GiftManager.confirmDelete" in shell
    assert "GridUtils.resetDeleteButtonStates" in shell
    assert "hidden.bs.modal" in shell
    assert "htmx:responseError" in shell
    assert "data-confirm-title" in shell

    # Other entry points delegate instead of re-implementing it
    assert "GiftManager.confirmDelete" in touch
    assert "modalBody" not in touch
    assert "handleDeleteFromDetail" not in detail
    assert "confirmModal" not in detail


def test_native_confirm_dialogs_are_limited_to_fallback_and_group_move():
    allowed = {
        "templates/gift_manager/fallback/includes/fallback_actions.html",
        "templates/gift_manager/fallback/base_fallback.html",
        # Confirms a drag-and-drop move, not a deletion
        "templates/gift_manager/includes/person_group_management_grid_script.html",
    }
    root = PROJECT_ROOT / "gift_manager"
    offenders = []
    for path in [*root.glob("templates/**/*.html"), *root.glob("static/**/*.js")]:
        rel = path.relative_to(root).as_posix()
        if rel in allowed:
            continue
        text = read(path)
        if re.search(r"(?<![\w.])confirm\(", text) or "window.confirm(" in text:
            offenders.append(rel)
    assert offenders == []


def test_core_utils_contract():
    script = read(STATIC_ROOT / "js/core-utils.js")

    assert "window.GMUtils = GMUtils" in script
    for fn in (
        "escapeHtml",
        "escapeAttribute",
        "sanitizeUrl",
        "safeUrl",
        "getCookie",
        "getCsrfToken",
        "showNotification",
        "flushNotifications",
    ):
        assert fn in script

    if NODE_BIN is None:
        return

    node_script = r"""
const fs = require("fs");
const vm = require("vm");

const events = [];
let cookieString = "csrftoken=abc123token; sessionid=xyz";
const context = {
  window: {},
  document: {
    get cookie() { return cookieString; },
    set cookie(val) { cookieString = val; },
    querySelector: (sel) => {
      if (sel === 'input[name="csrfmiddlewaretoken"]') {
        return { value: "doc-token" };
      }
      return null;
    },
    dispatchEvent: (ev) => { events.push(ev); },
    addEventListener: () => {},
  },
  CustomEvent: function(type, opts) { this.type = type; this.detail = opts ? opts.detail : {}; },
  console,
};
vm.createContext(context);
vm.runInContext(
  fs.readFileSync("gift_manager/static/gift_manager/js/core-utils.js", "utf8"),
  context
);

const { window } = context;
const GMUtils = window.GMUtils;
function assert(cond, msg) { if (!cond) throw new Error(msg); }

// HTML escaping
const payload = '<img src=x onerror="alert(1)">';
assert(GMUtils.escapeHtml(payload) === '&lt;img src=x onerror=&quot;alert(1)&quot;&gt;', "escapeHtml");
assert(GMUtils.escapeAttribute("a&b'c") === 'a&amp;b&#39;c', "escapeAttribute");

// URL sanitization
assert(GMUtils.sanitizeUrl("javascript:alert(1)") === '#', "rejects javascript:");
assert(GMUtils.sanitizeUrl("//evil.com/phish") === '#', "rejects protocol-relative");
assert(GMUtils.sanitizeUrl("/gifts/123/?foo=1#bar") === '/gifts/123/?foo=1#bar', "accepts local relative");
assert(GMUtils.sanitizeUrl("https://example.com/gifts") === 'https://example.com/gifts', "accepts https");
assert(
  GMUtils.safeUrl('https://example.com/test?a="b"') === 'https://example.com/test?a=&quot;b&quot;',
  "safeUrl escapes attribute"
);

// Cookie and CSRF
assert(GMUtils.getCookie("csrftoken") === "abc123token", "parses cookie");
assert(GMUtils.getCookie("nonexistent") === null, "returns null for missing cookie");
// Cookie token takes precedence to prevent 403s from stale form inputs across tabs
const mockForm = {
  querySelector: (sel) => (sel === 'input[name="csrfmiddlewaretoken"]' ? { value: "form-token" } : null),
};
assert(GMUtils.getCsrfToken(mockForm) === "abc123token", "cookie token preferred over form input");

// When cookie is missing, fall back to explicit form input, then document input
context.document.cookie = "";
assert(GMUtils.getCsrfToken(mockForm) === "form-token", "fallback to form input when cookie absent");
assert(GMUtils.getCsrfToken() === "doc-token", "fallback to document input when no form");

// Early notification queueing and flush (stub only queues, never dispatches DOM event)
GMUtils.showNotification("Early alert", "warning");
assert(events.length === 0, "early stub queues without DOM dispatch to avoid recursion");

const received = [];
window.showNotification = (msg, type) => { received.push({ msg, type }); };
GMUtils.flushNotifications();
assert(received.length === 1, "queued notification flushed");
assert(received[0].msg === "Early alert" && received[0].type === "warning", "flushed content matches");

// Subsequent showNotification calls delegate directly to window.showNotification
GMUtils.showNotification("Direct alert", "success");
assert(received.length === 2 && received[1].msg === "Direct alert", "delegates to window.showNotification");
"""

    subprocess.run(  # noqa: S603 - fixed Node.js test harness with no shell.
        [NODE_BIN, "-e", node_script],
        cwd=PROJECT_ROOT,
        check=True,
        text=True,
    )


def test_warning_colors_align_on_theme_warning_tokens():
    theme_styles = read(STATIC_ROOT / "css/theme.css")
    modern_ux_styles = read(STATIC_ROOT / "css/modern-ux.css")
    received_styles = read(STATIC_ROOT / "css/received-gifts.css")
    permission_styles = read(STATIC_ROOT / "css/permission-ui.css")
    inline_styles = read(STATIC_ROOT / "css/inline-editing.css")
    touch_styles = read(STATIC_ROOT / "css/touch-gestures.css")

    assert "--bs-warning: #f59e0b;" in theme_styles
    assert "--bs-warning-rgb: 245, 158, 11;" in theme_styles
    assert "--bs-warning: #d97706;" in theme_styles
    assert "--bs-warning-rgb: 217, 119, 6;" in theme_styles

    # Button variants inherit the dashboard badge warning tokens cleanly without white-on-amber text
    btn_warning_block = css_block(theme_styles, ".btn-warning")
    assert "rgb(var(--bs-warning-rgb))" in btn_warning_block
    assert "color: #111827;" in btn_warning_block

    badge_warning_block = css_block(theme_styles, ".badge.bg-warning")
    assert "color: #111827;" in badge_warning_block

    assert "received-gift-pending-btn" not in received_styles
    assert "--color-warning-dark" not in modern_ux_styles

    for label, content in [
        ("permission-ui.css", permission_styles),
        ("inline-editing.css", inline_styles),
        ("touch-gestures.css", touch_styles),
    ]:
        assert "#ffc107" not in content, f"Legacy #ffc107 warning color found in {label}"
