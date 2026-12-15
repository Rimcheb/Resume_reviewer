// Keep one unpublished submission in this tab. Never store files or credentials.
(() => {
    const key = "resume-reviewer:unpublished";
    const owner = document.body.dataset.draftOwner;
    const form = document.querySelector("[data-new-resume]");
    let draft;
    try {
        draft = JSON.parse(sessionStorage.getItem(key));
        if (!owner || draft?.owner !== owner || document.body.hasAttribute("data-submitted")) {
            sessionStorage.removeItem(key);
            draft = null;
        }
    } catch {
        // Storage may be disabled. Warn on navigation if there is unsaved input.
        draft = null;
    }
    if (!form || !owner) return;

    const notice = document.getElementById("draft-note");
    const fields = form.elements;
    const file = fields.resume_file;
    let failed = false;
    let submitting = false;

    function save() {
        submitting = false;
        const values = {
            owner,
            text: fields.resume.value,
            format: fields.content_format.value,
            target: fields.target_field.value,
            request: fields.feedback_request.value,
            visibility: fields.private.value,
            mode: fields.input_mode.value,
        };
        const dirty = Boolean(values.text || values.target || values.request || values.visibility === "1");
        try {
            if (dirty) sessionStorage.setItem(key, JSON.stringify(values));
            else sessionStorage.removeItem(key);
            failed = false;
        } catch {
            failed = dirty;
        }
        if (failed) {
            notice.textContent = "Unpublished. This browser could not save your draft. Copy it before leaving.";
        } else if (file.files.length && !file.disabled) {
            notice.textContent = "Unpublished. Import the file before leaving. File selections cannot be restored.";
        } else {
            notice.textContent = dirty
                ? "Unpublished draft saved in this tab until you submit, sign out or close the tab."
                : "Unpublished. Drafts stay in this tab only.";
        }
        notice.hidden = false;
    }

    // An import, preview or validation response already contains the latest values.
    if (draft && form.dataset.newResume === "restore") {
        fields.resume.value = draft.text;
        fields.content_format.value = draft.format === "html" ? "html" : "plain";
        fields.target_field.value = draft.target;
        fields.feedback_request.value = draft.request;
        fields.private.value = draft.visibility === "1" ? "1" : "0";
        fields.input_mode.value = draft.mode === "paste" ? "paste" : "upload";
        notice.textContent = "Unpublished draft restored from this tab. Check the audience before submitting.";
        notice.hidden = false;
    } else {
        save();
    }

    form.addEventListener("input", save);
    form.addEventListener("change", save);
    form.addEventListener("submit", event => {
        // A submit button can import or preview. Clear only on confirmed publication.
        submitting = !event.defaultPrevented;
    });
    window.addEventListener("beforeunload", event => {
        if (!submitting && (failed || (file.files.length && !file.disabled))) {
            event.preventDefault();
            event.returnValue = true;
        }
    });
    window.addEventListener("pageshow", event => {
        // Recheck the current login instead of redisplaying a cached account's form.
        if (event.persisted) window.location.reload();
    });
})();
