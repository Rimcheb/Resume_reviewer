// Refuse files over the upload limit before they are sent (#141).
// Hosts such as Vercel reject very large requests before the app runs, so without
// this check people see the host's raw 413 page instead of our message.
// The server still enforces the same limit; this only stops the upload early.
const fileInput = document.getElementById("resume_file");
const tooBig = document.getElementById("file-too-big");
const maxBytes = Number(fileInput.dataset.maxBytes);
const fileDescription = fileInput.getAttribute("aria-describedby");

function showSizeError(over) {
    tooBig.hidden = !over;
    fileInput.setAttribute("aria-describedby", over ? `${fileDescription} ${tooBig.id}` : fileDescription);
}

function fileIsTooBig() {
    const file = fileInput.files[0];
    const over = Boolean(file) && file.size > maxBytes;
    showSizeError(over);
    if (over) {
        fileInput.value = "";  // never send it; the rest of the form is kept
    }
    return over;
}

fileInput.addEventListener("change", fileIsTooBig);
fileInput.form.addEventListener("submit", (event) => {
    if (fileIsTooBig()) {
        event.preventDefault();
    }
});

const uploadMode = document.getElementById("mode-upload");
const pasteMode = document.getElementById("mode-paste");

function syncInputMode() {
    fileInput.disabled = pasteMode.checked;
    showSizeError(false);
}

uploadMode.addEventListener("change", syncInputMode);
pasteMode.addEventListener("change", syncInputMode);
window.addEventListener("pageshow", syncInputMode);
syncInputMode();
