// Initialization
/** Enhance the form containing the supplied editor controls when Quill is available. */
function initializeResumeEditor(container) {
    const form = container.closest("form");
    const resume = form.elements.namedItem("resume");
    const format = form.elements.namedItem("content_format");
    const editor = new Quill(container.querySelector("[data-editor-surface]"), {
        formats: ["header", "size", "bold", "italic", "underline", "list"],
        modules: {
            toolbar: container.querySelector(".resume-toolbar"),
            // Leave Tab and Shift+Tab available for normal focus navigation.
            keyboard: { bindings: { tab: null, "remove tab": null, indent: null, outdent: null } },
        },
    });
    editor.root.setAttribute("role", "textbox");
    editor.root.setAttribute("aria-multiline", "true");
    editor.root.setAttribute("aria-labelledby", "resume-label");
    editor.root.setAttribute("aria-describedby", "resume-note");
    loadResume(editor, resume.value, format.value);
    editor.history.clear();
    if (form.hasAttribute("data-new-resume")) {
        editor.on("text-change", () => {
            prepareResumeSubmission(editor, resume, format);
            resume.dispatchEvent(new Event("input", { bubbles: true }));
        });
    }
    form.addEventListener("submit", () => prepareResumeSubmission(editor, resume, format));
    resume.hidden = true;
    container.hidden = false;
}

// Loading saved content
/** Load the textarea value according to the format supplied by the form. */
function loadResume(editor, value, format) {
    if (format === "html") {
        editor.setContents(editor.clipboard.convert({ html: value }));
    } else {
        // Load literal text, including angle brackets and any final blank line.
        editor.setText(value + "\n");
    }
}

// Preparing the form submission
/** Export semantic lists and put size classes on spans as required by the form contract. */
function formattedResumeHtml(editor) {
    const content = document.createElement("template");
    content.innerHTML = editor.getSemanticHTML();
    for (const element of content.content.querySelectorAll(
        ":not(span):is(.ql-size-small, .ql-size-large, .ql-size-huge)"
    )) {
        // Quill combines inline formats on one element, such as strong. Only spans retain sizes.
        const size = document.createElement("span");
        size.className = element.className;
        element.removeAttribute("class");
        size.append(...element.childNodes);
        element.append(size);
    }
    // Quill exports every regular space as &nbsp;. Restore a wrapping point in each run.
    return content.innerHTML.replace(/&nbsp;(?!&nbsp;)/g, " ");
}

/** Update the existing form fields immediately before the browser submits them. */
function prepareResumeSubmission(editor, resume, format) {
    const formatted = editor.getContents().ops.some((operation) => operation.attributes);
    // The format tells Flask whether this value is literal text or HTML.
    if (format.value === "html" || formatted) {
        format.value = "html";
        resume.value = formattedResumeHtml(editor);
    } else {
        resume.value = editor.getText().slice(0, -1);
    }
}

const resumeEditor = document.querySelector("[data-resume-editor]");
if (resumeEditor && typeof Quill === "function") {
    initializeResumeEditor(resumeEditor);
}
