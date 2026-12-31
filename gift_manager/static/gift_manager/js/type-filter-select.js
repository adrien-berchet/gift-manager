/**
 * Type-to-filter selectors: a <select data-type-filter> becomes a text field that narrows a list
 * of its options while the user types (ARIA combobox pattern).
 *
 * The native select stays in place, invisible under the field: it remains the submitted value, the
 * source of the options and what the rest of the page listens to ("change"), and it still works
 * without JavaScript. The text field has no name, so what is typed is never submitted.
 *
 * With "multiple", the field stays a search: each choice joins a row of buttons under it, which
 * remove it, and leaves the list.
 *
 * With data-create-in, the text typed can also name a new object: its fields are in the fieldset of
 * that id, disabled while an existing object is chosen so that they are not submitted.
 *
 * form-initializer.js enhances the selects of every form, including those loaded by HTMX.
 */
(function (window, document) {
    "use strict";

    const GAP = 4; // between the field and its list
    const MARGIN = 8; // between the list and the edge of the visible area
    const MAX_HEIGHT = 320; // with a mouse or a keyboard; by touch the list takes all the room
    const MIN_ROOM_BELOW = 160;
    const LABEL_ROOM = 48; // kept above a field scrolled to the top, for its label

    // Keys that insert or delete text without naming it: accents, on-screen keyboards, IMEs
    const UNNAMED_TEXT_KEYS = ["Backspace", "Delete", "Dead", "Unidentified", "Process"];

    const fields = new WeakMap(); // select -> TypeFilterField
    let openField = null; // only one list is open at a time
    let lastPointerType = ""; // of the last interaction: "touch", "mouse", "pen", or "" (keyboard)

    function translate(key, fallback) {
        return window.GiftManager?.i18n?.[key] || fallback;
    }

    function createElement(tag, className, attributes = {}) {
        const element = document.createElement(tag);
        element.className = className;
        Object.entries(attributes).forEach(([name, value]) => element.setAttribute(name, value));
        return element;
    }

    function createIcon(className, iconClass) {
        const icon = createElement("span", className, { "aria-hidden": "true" });
        icon.appendChild(createElement("i", `fas ${iconClass}`));
        return icon;
    }

    function optionLabel(option) {
        return option.textContent.trim().replace(/\s+/g, " ");
    }

    /** The part of the page not covered by the on-screen keyboard. */
    function visibleArea() {
        const viewport = window.visualViewport;
        const top = viewport ? viewport.offsetTop : 0;
        return { top: top, bottom: top + (viewport ? viewport.height : window.innerHeight) };
    }

    /** The height of the navbar fixed over the page (app-shell.js pads the body by it). */
    function navbarHeight() {
        return parseFloat(window.getComputedStyle(document.body).paddingTop) || 0;
    }

    function scrollingAncestor(element) {
        let parent = element.parentElement;
        while (parent && parent !== document.body) {
            if (/auto|scroll/.test(window.getComputedStyle(parent).overflowY)) return parent;
            parent = parent.parentElement;
        }
        return null;
    }

    /** The choices of the select, in order: sections with a heading, or null for loose options. */
    function readSections(select) {
        const sections = [];
        Array.from(select.children).forEach((child) => {
            if (child.tagName === "OPTGROUP") {
                sections.push({ heading: child.label, options: Array.from(child.children) });
            } else {
                const last = sections[sections.length - 1];
                if (last && last.heading === null) {
                    last.options.push(child);
                } else {
                    sections.push({ heading: null, options: [child] });
                }
            }
        });
        return sections.map((section) => ({
            heading: section.heading,
            // The blank option is not a choice: the field's placeholder and clear button cover it
            options: section.options.filter(
                (option) =>
                    option.value !== "" && !option.disabled && !(select.multiple && option.selected)
            ),
        }));
    }

    const collapseSpaces = (text) => text.trim().replace(/\s+/g, " ");

    class TypeFilterField {
        constructor(select) {
            this.select = select;
            this.id = select.id || `type-filter-${Math.random().toString(36).slice(2, 10)}`;
            this.label = select.labels?.[0] || null;
            this.required = select.required;
            this.blankOption = Array.from(select.options).find((option) => option.value === "");
            this.newObject = document.getElementById(select.dataset.createIn);
            this.popup = null;
            this.backdrop = null;
            this.items = [];
            this.active = null;
            this.refocusing = false;

            this.build();
            if (this.newObject) this.buildNewObject();
            if (select.multiple) this.buildChoices();
            this.listen();
            this.showSelection();
        }

        // ---- Setup -------------------------------------------------------------------------

        build() {
            const { select } = this;
            this.wrapper = createElement("div", "type-filter");
            this.input = createElement("input", "form-control type-filter-input", {
                type: "text",
                id: `${this.id}_filter`,
                role: "combobox",
                "aria-autocomplete": "list",
                "aria-expanded": "false",
                autocomplete: "off",
                autocapitalize: "off",
                autocorrect: "off",
                spellcheck: "false",
                enterkeyhint: "done",
                // No on-screen keyboard until the user asks for it (see handleClick). It changes
                // nothing for a physical keyboard.
                inputmode: "none",
            });
            this.clearButton = createElement("button", "type-filter-clear", {
                type: "button",
                id: `${this.id}_clear`,
                "aria-label": translate("clearSelection", "Clear selection"),
            });
            this.clearButton.appendChild(createElement("i", "fas fa-times", { "aria-hidden": "true" }));

            if (this.label) {
                this.label.id = this.label.id || `${this.id}_label`;
                this.label.htmlFor = this.input.id;
                this.clearButton.setAttribute(
                    "aria-labelledby",
                    `${this.clearButton.id} ${this.label.id}`
                );
            }
            ["aria-describedby", "aria-invalid", "aria-label"].forEach((name) => {
                if (select.hasAttribute(name)) {
                    this.input.setAttribute(name, select.getAttribute(name));
                }
            });
            if (this.required) this.input.setAttribute("aria-required", "true");
            this.input.disabled = select.disabled;

            // The browser reports a missing choice on the control the user sees: showChoice()
            // moves the constraint to the text field
            select.required = false;
            select.tabIndex = -1;
            select.setAttribute("aria-hidden", "true");
            select.classList.add("type-filter-native");

            select.before(this.wrapper);
            this.wrapper.append(
                select,
                createIcon("type-filter-icon type-filter-icon--search", "fa-search"),
                this.input,
                this.clearButton,
                createIcon("type-filter-icon type-filter-icon--toggle", "fa-chevron-down")
            );
        }

        buildNewObject() {
            const { newObject } = this;
            this.nameFields = newObject.dataset.nameFields
                .split(" ")
                .map((id) => document.getElementById(id));
            this.nameFields.forEach((field) => {
                field.addEventListener("input", () => this.showChoice());
            });
            newObject.querySelectorAll("[data-without-script]").forEach((element) => {
                element.hidden = true;
            });
            this.isNew = "requested" in newObject.dataset;

            this.newTag = createElement("span", "type-filter-new", { id: `${this.id}_new` });
            this.newTag.textContent = translate("newObject", "New");
            this.clearButton.before(this.newTag);
            const description = this.input.getAttribute("aria-describedby") || "";
            this.input.setAttribute("aria-describedby", `${this.newTag.id} ${description}`.trim());
        }

        buildChoices() {
            this.choices = createElement("div", "type-filter-choices", { role: "group" });
            if (this.label) this.choices.setAttribute("aria-labelledby", this.label.id);
            this.wrapper.after(this.choices);
        }

        listen() {
            const { input, select } = this;
            input.addEventListener("click", () => this.handleClick());
            input.addEventListener("keydown", (event) => this.handleKeydown(event));
            input.addEventListener("input", () => this.handleInput());
            input.addEventListener("paste", () => this.selectTextWhenClosed());
            input.addEventListener("focusout", ({ relatedTarget }) => {
                // A side panel takes the focus once open, and accessibility.js gives it back
                const isPanelOpening = relatedTarget?.matches(".offcanvas.showing");
                if (!this.refocusing && !isPanelOpening) this.leave();
            });
            // What is typed is not a change of the form: keep it from listeners of the form
            ["input", "change"].forEach((type) => {
                input.addEventListener(type, (event) => event.stopPropagation());
            });
            this.clearButton.addEventListener("click", () => {
                if (this.isNew) this.cancelNew();
                this.setValue("");
                input.focus({ preventScroll: true });
            });

            // The page may change the value, or focus the field (a link of the error summary)
            select.addEventListener("change", () => this.showSelection());
            select.addEventListener("focus", () => input.focus());
            select.form?.addEventListener("reset", () => window.setTimeout(() => this.showSelection()));
        }

        // ---- State -------------------------------------------------------------------------

        get isOpen() {
            return openField === this;
        }

        /** The choice shown in the field: a multiple selector shows its choices under it. */
        get selectedOption() {
            if (this.select.multiple) return null;
            const option = this.select.selectedOptions[0];
            return option && option.value !== "" ? option : null;
        }

        /** Shown without a choice. */
        get prompt() {
            return (
                this.select.dataset.placeholder ||
                (this.blankOption ? optionLabel(this.blankOption) : "")
            );
        }

        get newName() {
            return collapseSpaces(this.nameFields.map((field) => field.value).join(" "));
        }

        /**
         * Show what is selected now. Opening and closing the list only call showChoice(): pressing a
         * choice's button closes the list, and a button replaced at that time would lose the click.
         */
        showSelection() {
            if (this.choices) this.showChoices();
            this.showChoice();
        }

        /** Closed, the field shows the choice; open, it holds the search over a greyed choice. */
        showChoice() {
            const option = this.selectedOption;
            if (option && this.isNew) this.clearNewObject();
            if (this.newObject) this.showNewObject();
            const label = this.isNew ? this.newName : option ? optionLabel(option) : "";
            if (!this.isOpen) this.input.value = label;
            this.input.placeholder = label || this.prompt;
            this.input.required = this.required && !this.isOpen;
            this.clearButton.hidden =
                this.isOpen || !this.blankOption || this.required || !(option || this.isNew);
        }

        showChoices() {
            this.choices.replaceChildren(
                ...Array.from(this.select.selectedOptions, (option) => {
                    const name = optionLabel(option);
                    const button = createElement("button", "type-filter-choice", {
                        type: "button",
                        "aria-label": translate("removeChoice", "Remove {name}").replace(
                            "{name}",
                            () => name
                        ),
                    });
                    button.append(
                        name,
                        createElement("i", "fas fa-times", { "aria-hidden": "true" })
                    );
                    button.addEventListener("click", () => {
                        this.setSelected(option, false);
                        this.input.focus({ preventScroll: true });
                    });
                    return button;
                })
            );
        }

        showNewObject() {
            const { isNew, newObject } = this;
            newObject.hidden = newObject.disabled = !isNew;
            this.newTag.hidden = !isNew || this.isOpen;
            // Another form of the page can have the same ids
            const replaced = newObject.form.elements[newObject.dataset.replaces];
            if (replaced) replaced.hidden = replaced.disabled = isNew;
        }

        /** Take the text as the name of a new object: the last field gets all but the first words. */
        createNew(text) {
            // Opened and left as it was: keep how the user divided it between the fields
            if (this.isNew && text === this.newName) return;
            const [first, ...others] = text.split(/\s+/);
            const names = this.nameFields.length > 1 ? [first, others.join(" ")] : [text];
            this.select.value = "";
            this.isNew = true;
            this.nameFields.forEach((field, index) => { field.value = names[index]; });
            this.showChoice();
            this.notifyNewObject();
        }

        cancelNew() {
            this.clearNewObject();
            this.showChoice();
            this.notifyNewObject();
        }

        /** Empty all its fields, folded ones included: the next new object must not get them. */
        clearNewObject() {
            const { newObject } = this;
            this.isNew = false;
            newObject.querySelectorAll("[name]").forEach((field) => {
                if (field.type !== "radio") {
                    field.value = "";
                    field._flatpickr?.clear(false);
                } else if (field.value === newObject.dataset.defaultChoice && !field.checked) {
                    field.checked = true;
                    field.dispatchEvent(new Event("change", { bubbles: true }));
                }
            });
            this.clearNewObjectErrors();
        }

        /** The errors of the last save were about the object that is given up, not the next one. */
        clearNewObjectErrors() {
            const { newObject } = this;
            newObject.querySelectorAll(".invalid-feedback").forEach((error) => error.remove());
            newObject.querySelectorAll(".has-errors").forEach((group) => {
                group.classList.remove("has-errors");
            });
            newObject.querySelectorAll("[aria-invalid]").forEach((field) => {
                field.removeAttribute("aria-invalid");
            });
            const summary = newObject.form.querySelector(".form-error-summary");
            if (!summary) return;
            summary.querySelectorAll("a").forEach((link) => {
                if (newObject.querySelector(link.hash)) link.closest("li").remove();
            });
            if (!summary.querySelector("li")) summary.remove();
        }

        /** The rest of the page follows the choice: the dates come from the event, new or not. */
        notifyNewObject() {
            this.input.removeAttribute("aria-invalid");
            this.select.dispatchEvent(new Event("change", { bubbles: true }));
        }

        setValue(value) {
            if (this.select.value === value) return;
            this.select.value = value;
            this.notifyChoice();
        }

        /** Add or remove one choice of a multiple selector. */
        setSelected(option, selected) {
            option.selected = selected;
            this.notifyChoice();
            // The field stays empty, so nothing else tells a screen reader what changed
            const message = selected
                ? translate("choiceAdded", "{name} added")
                : translate("choiceRemoved", "{name} removed");
            window.accessibilityManager?.announceToScreenReader(
                message.replace("{name}", () => optionLabel(option))
            );
        }

        notifyChoice() {
            this.input.removeAttribute("aria-invalid");
            ["input", "change"].forEach((type) => {
                this.select.dispatchEvent(new Event(type, { bubbles: true }));
            });
        }

        // ---- Events ------------------------------------------------------------------------

        handleClick() {
            // With a mouse there is nothing to delay
            if (lastPointerType === "mouse") this.input.removeAttribute("inputmode");
            if (!this.isOpen) {
                // A new name can be corrected; an existing one is only searched again
                this.open({ search: this.isNew ? this.newName : "" });
            } else if (this.input.inputMode === "none") {
                // Second tap: the user wants to type. Browsers only show the keyboard for a field
                // that takes the focus after its input mode changed.
                this.input.removeAttribute("inputmode");
                this.refocus();
            }
        }

        handleInput() {
            if (!this.isOpen) this.open({ search: this.input.value });
            this.render();
        }

        handleKeydown(event) {
            if (event.isComposing) return;
            const { key } = event;
            if (this.isOpen) {
                this.handleOpenKeydown(event);
            } else if (key === "ArrowDown" || key === "ArrowUp") {
                event.preventDefault();
                event.stopPropagation();
                this.open();
                if (!this.active) this.moveActive(key === "ArrowDown" ? 1 : -1);
            } else if (
                UNNAMED_TEXT_KEYS.includes(key) ||
                (key.length === 1 && !event.ctrlKey && !event.metaKey)
            ) {
                // Typing replaces the choice shown in the field instead of editing its text
                this.selectTextWhenClosed();
            }
        }

        handleOpenKeydown(event) {
            const { key } = event;
            if (key === "Tab") {
                this.leave();
                return;
            }
            const actions = {
                ArrowDown: () => this.moveActive(1),
                ArrowUp: () => (event.altKey ? this.close() : this.moveActive(-1)),
                PageDown: () => this.moveActive(10, { wrap: false }),
                PageUp: () => this.moveActive(-10, { wrap: false }),
                Enter: () => {
                    if (this.active) this.pick(this.active);
                },
                Escape: () => this.closeAndKeepFocus(),
            };
            if (!actions[key]) return;
            // Not for the page: Escape would close the panel and Enter submit the form
            event.preventDefault();
            event.stopPropagation();
            actions[key]();
        }

        selectTextWhenClosed() {
            if (!this.isOpen) this.input.select();
        }

        /** Focus the field again, so that the on-screen keyboard follows its input mode. */
        refocus() {
            this.refocusing = true;
            this.input.blur();
            this.input.focus({ preventScroll: true });
            this.refocusing = false;
        }

        // ---- List --------------------------------------------------------------------------

        open({ search = "" } = {}) {
            if (this.isOpen || this.input.disabled) return;
            openField?.close();
            openField = this;
            this.byTouch = lastPointerType === "touch" || lastPointerType === "pen";
            this.sections = readSections(this.select);

            this.input.value = search;
            this.input.setAttribute("aria-expanded", "true");
            this.wrapper.classList.add("type-filter--open");
            this.showChoice();
            this.buildPopup();
            this.render();
            this.makeRoom();
            this.position();
            this.scrollToActive();
        }

        buildPopup() {
            // Inside the panel, whose focus trap and stacking would shut out a list in the body
            const host = this.wrapper.closest(".offcanvas, .modal") || document.body;
            this.popup = createElement("div", "type-filter-popup");
            this.popup.classList.toggle("type-filter-popup--touch", this.byTouch);
            this.list = createElement("div", "type-filter-list", {
                role: "listbox",
                id: `${this.id}_list`,
                tabindex: "-1",
            });
            if (this.label) this.list.setAttribute("aria-labelledby", this.label.id);
            this.empty = createElement("div", "type-filter-empty");
            this.popup.append(this.empty, this.list);
            this.input.setAttribute("aria-controls", this.list.id);

            // Pressing the list or the dimmed page must not take the focus from the field
            this.popup.addEventListener("mousedown", (event) => event.preventDefault());
            this.popup.addEventListener("click", (event) => {
                const element = event.target.closest('[role="option"]');
                const item = this.items.find((candidate) => candidate.element === element);
                if (item) this.pick(item);
            });

            if (this.byTouch) {
                this.backdrop = createElement("div", "type-filter-backdrop");
                this.backdrop.addEventListener("mousedown", (event) => event.preventDefault());
                this.backdrop.addEventListener("click", () => this.closeAndKeepFocus());
                host.appendChild(this.backdrop);
            }
            host.appendChild(this.popup);
        }

        /** Fill the list with the entries that match the search. */
        render() {
            const query = this.input.value;
            const selected = this.selectedOption;
            const content = document.createDocumentFragment();
            this.items = [];

            this.sections.forEach((section, sectionIndex) => {
                const elements = [];
                section.options.forEach((option) => {
                    const label = optionLabel(option);
                    const ranges = window.TextMatch.findRanges(label, query);
                    if (!ranges) return;
                    const element = createElement("div", "type-filter-option", {
                        role: "option",
                        id: `${this.id}_option_${this.items.length}`,
                        "aria-selected": "false",
                    });
                    if (option === selected) element.setAttribute("aria-current", "true");
                    element.append(...this.highlight(label, ranges));
                    elements.push(element);
                    this.items.push({ option: option, element: element });
                });
                if (!elements.length) return;
                content.append(...this.wrapSection(section.heading, sectionIndex, elements));
            });

            const isEmpty = this.items.length === 0;
            const newName = collapseSpaces(query);
            if (this.newObject && newName && !this.isListed(newName)) {
                content.append(this.createItem(newName));
            }
            this.list.replaceChildren(content);
            this.list.scrollTop = 0;
            this.list.hidden = this.items.length === 0;
            this.empty.hidden = !isEmpty;
            if (isEmpty) {
                this.empty.textContent = this.isChosen(query)
                    ? translate("alreadyChosen", "Already chosen")
                    : this.select.dataset.noMatch || translate("noMatch", "No match");
                window.accessibilityManager?.announceToScreenReader(this.empty.textContent);
            }

            // Enter picks the first match of a search; without one, the current choice stands out
            const current = this.items.find((item) => item.option === selected);
            this.position({ keepSide: true });
            this.setActive(query.trim() ? this.items[0] : current);
        }

        /** Whether the search finds a choice of a multiple selector, which its list leaves out. */
        isChosen(query) {
            return (
                this.select.multiple &&
                Array.from(this.select.selectedOptions).some((option) =>
                    window.TextMatch.findRanges(optionLabel(option), query)
                )
            );
        }

        isListed(name) {
            const key = name.toLocaleLowerCase();
            return this.items.some(
                ({ option }) => optionLabel(option).toLocaleLowerCase() === key
            );
        }

        /** The last entry of the list, which creates an object with the name typed. */
        createItem(name) {
            const element = createElement("div", "type-filter-option type-filter-option--create", {
                role: "option",
                id: `${this.id}_option_new`,
                "aria-selected": "false",
            });
            element.append(
                createIcon("me-2", "fa-plus"),
                translate("createNew", "Create “{name}”").replace("{name}", () => name)
            );
            this.items.push({ newName: name, element: element });
            return element;
        }

        wrapSection(heading, sectionIndex, elements) {
            if (heading === null) return elements;
            const title = createElement("div", "type-filter-heading", {
                id: `${this.id}_heading_${sectionIndex}`,
                role: "presentation",
            });
            title.textContent = heading;
            const group = createElement("div", "type-filter-group", {
                role: "group",
                "aria-labelledby": title.id,
            });
            group.append(title, ...elements);
            return [group];
        }

        highlight(label, ranges) {
            const nodes = [];
            let position = 0;
            ranges.forEach(([start, end]) => {
                nodes.push(document.createTextNode(label.slice(position, start)));
                const mark = createElement("mark", "type-filter-match");
                mark.textContent = label.slice(start, end);
                nodes.push(mark);
                position = end;
            });
            nodes.push(document.createTextNode(label.slice(position)));
            return nodes;
        }

        /** aria-selected follows the active entry, as screen readers expect of a combobox. */
        setActive(item) {
            this.active?.element.classList.remove("type-filter-option--active");
            this.active?.element.setAttribute("aria-selected", "false");
            this.active = item || null;
            if (!item) {
                this.input.removeAttribute("aria-activedescendant");
                return;
            }
            item.element.classList.add("type-filter-option--active");
            item.element.setAttribute("aria-selected", "true");
            this.input.setAttribute("aria-activedescendant", item.element.id);
            this.scrollToActive();
        }

        moveActive(step, { wrap = true } = {}) {
            const count = this.items.length;
            if (!count) return;
            const current = this.items.indexOf(this.active);
            let index = current + step;
            if (current === -1) {
                index = step > 0 ? 0 : count - 1;
            } else if (wrap) {
                index = (index + count) % count;
            } else {
                index = Math.min(Math.max(index, 0), count - 1);
            }
            this.setActive(this.items[index]);
        }

        /** Scroll the list only: scrollIntoView() could also move the form behind it. */
        scrollToActive() {
            if (!this.active) return;
            const listRect = this.list.getBoundingClientRect();
            const rect = this.active.element.getBoundingClientRect();
            // Keep the heading of the section in view above its first entry
            const heading = this.active.element.previousElementSibling;
            const top = heading?.classList.contains("type-filter-heading")
                ? heading.getBoundingClientRect().top
                : rect.top;
            if (top < listRect.top) {
                this.list.scrollTop -= listRect.top - top;
            } else if (rect.bottom > listRect.bottom) {
                this.list.scrollTop += rect.bottom - listRect.bottom;
            }
        }

        pick(item) {
            this.closeAndKeepFocus();
            if (item.newName) {
                this.createNew(item.newName);
            } else if (this.select.multiple) {
                this.setSelected(item.option, true);
            } else {
                this.setValue(item.option.value);
            }
        }

        /** Move on to another field: a name that matches nothing in the list is a new one. */
        leave() {
            const [item, ...others] = this.items;
            this.close();
            if (item?.newName && others.length === 0) this.createNew(item.newName);
        }

        close() {
            if (!this.isOpen) return;
            openField = null;
            this.popup.remove();
            this.backdrop?.remove();
            this.popup = null;
            this.backdrop = null;
            this.items = [];
            this.active = null;
            this.wrapper.classList.remove("type-filter--open");
            this.input.setAttribute("aria-expanded", "false");
            this.input.removeAttribute("aria-controls");
            this.input.removeAttribute("aria-activedescendant");
            this.input.setAttribute("inputmode", "none");
            this.showChoice();
        }

        /** Close after a choice or a dismissal: the field keeps the focus, without the keyboard. */
        closeAndKeepFocus() {
            const { byTouch } = this;
            const hadKeyboard = this.input.inputMode !== "none";
            this.close();
            if (byTouch && hadKeyboard) this.refocus();
        }

        // ---- Position ----------------------------------------------------------------------

        /** By touch, scroll the form to leave the list as much height as it can use. */
        makeRoom() {
            if (!this.byTouch) return;
            const room = visibleArea().bottom - this.input.getBoundingClientRect().bottom;
            if (this.naturalHeight() > room - GAP - MARGIN) {
                const covered = scrollingAncestor(this.wrapper) ? 0 : navbarHeight();
                // Not on the input: its CSS transition would delay the new margin
                this.wrapper.style.scrollMarginTop = `${covered + LABEL_ROOM}px`;
                this.wrapper.scrollIntoView({ block: "start", behavior: "instant" });
            }
        }

        naturalHeight() {
            const borders = this.popup.offsetHeight - this.popup.clientHeight;
            const empty = this.empty.hidden ? 0 : this.empty.offsetHeight;
            return empty + (this.list.hidden ? 0 : this.list.scrollHeight) + borders;
        }

        /**
         * Place the list under the field, or above it when there is more room there, within the
         * area left by the on-screen keyboard. The list stays on the same side while typing.
         */
        position({ keepSide = false } = {}) {
            const rect = this.input.getBoundingClientRect();
            const area = visibleArea();
            const below = area.bottom - rect.bottom - GAP - MARGIN;
            const above = rect.top - area.top - GAP - MARGIN;
            if (!keepSide || this.isAbove === undefined) {
                const wanted = Math.min(this.naturalHeight(), MIN_ROOM_BELOW);
                this.isAbove = below < wanted && above > below;
            }
            const room = Math.max(this.isAbove ? above : below, 0);
            const style = this.popup.style;
            style.maxHeight = `${this.byTouch ? room : Math.min(room, MAX_HEIGHT)}px`;
            style.width = `${rect.width}px`;

            // Measured from where the browser puts it at 0,0, wherever its container starts
            style.left = "0px";
            style.top = "0px";
            const origin = this.popup.getBoundingClientRect();
            const top = this.isAbove ? rect.top - GAP - origin.height : rect.bottom + GAP;
            style.left = `${rect.left - origin.left}px`;
            style.top = `${top - origin.top}px`;
            this.cutBackdrop(rect);
        }

        /** Leave a hole over the field in the dimmed area, so that it can be tapped again. */
        cutBackdrop(rect) {
            if (!this.backdrop) return;
            const origin = this.backdrop.getBoundingClientRect();
            const left = `${rect.left - origin.left - GAP}px`;
            const right = `${rect.right - origin.left + GAP}px`;
            const top = `${rect.top - origin.top - GAP}px`;
            const bottom = `${rect.bottom - origin.top + GAP}px`;
            this.backdrop.style.clipPath =
                "polygon(evenodd, 0 0, 100% 0, 100% 100%, 0 100%, 0 0, " +
                `${left} ${top}, ${right} ${top}, ${right} ${bottom}, ${left} ${bottom}, ` +
                `${left} ${top}, 0 0)`;
        }

        /** Follow the field when the page scrolls, and close once it is scrolled out of sight. */
        follow() {
            const rect = this.input.getBoundingClientRect();
            const area = visibleArea();
            const container = scrollingAncestor(this.wrapper)?.getBoundingClientRect() || {
                top: Math.max(area.top, navbarHeight()),
                bottom: area.bottom,
            };
            const middle = (rect.top + rect.bottom) / 2;
            if (middle < container.top || middle > container.bottom) {
                this.close();
                return;
            }
            this.position();
        }
    }

    function enhance(select) {
        if (fields.has(select)) return;
        fields.set(select, new TypeFilterField(select));
    }

    document.addEventListener("pointerdown", (event) => { lastPointerType = event.pointerType; }, true);
    document.addEventListener("keydown", () => { lastPointerType = ""; }, true);

    // The visible area changes with the window, the zoom and the on-screen keyboard
    const handleViewportChange = () => {
        if (!openField) return;
        openField.makeRoom();
        openField.follow();
    };
    window.addEventListener("resize", handleViewportChange);
    window.visualViewport?.addEventListener("resize", handleViewportChange);
    window.visualViewport?.addEventListener("scroll", () => openField?.follow());
    document.addEventListener(
        "scroll",
        (event) => {
            if (openField && !openField.popup.contains(event.target)) openField.follow();
        },
        true
    );

    // The list is placed relative to a side panel that slides in, then to the window. The panel
    // stops being its reference at the end of the transition, just after shown.bs.offcanvas.
    document.addEventListener("transitionend", ({ target, propertyName }) => {
        if (propertyName === "transform" && target.matches(".offcanvas.show")) openField?.follow();
    });

    // The panel closes, or a request replaces the form, while the list is open
    ["hide.bs.offcanvas", "hide.bs.modal"].forEach((type) => {
        document.addEventListener(type, () => openField?.close());
    });
    document.addEventListener("htmx:afterSwap", () => {
        if (openField && !openField.input.isConnected) openField.close();
    });

    // The browser restores the choices of a form when the user comes back to the page
    window.addEventListener("pageshow", () => {
        document.querySelectorAll("select[data-type-filter]").forEach((select) => {
            fields.get(select)?.showSelection();
        });
    });

    window.TypeFilterSelect = { enhance: enhance };
})(window, document);
