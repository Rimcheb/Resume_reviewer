const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
require("./draft_controls.test.cjs");
const { runInNewContext } = require("node:vm");

function runScript(file, globals) {
    const source = readFileSync(join(__dirname, "..", "static", file), "utf8");
    runInNewContext(source, globals);
}

function eventTarget(properties = {}) {
    const listeners = new Map();
    return Object.assign({
        addEventListener(name, listener) {
            listeners.set(name, listener);
        },
        dispatch(name, event) {
            listeners.get(name)(event);
        }
    }, properties);
}

test("a resumed review unlocks at the scheduled minimum and announces changes", () => {
    let now = 10000;
    const scheduled = [];
    function schedule(callback, delay, repeats = false) {
        scheduled.push({ callback, delay, repeats, at: now + delay });
        scheduled.sort((a, b) => a.at - b.at);
    }
    function advance(milliseconds) {
        const end = now + milliseconds;
        while (scheduled[0]?.at <= end) {
            const { callback, delay, repeats, at } = scheduled.shift();
            now = at;
            if (repeats) schedule(callback, delay, true);
            callback();
        }
        now = end;
    }

    const button = {};
    let message = "";
    let announcements = 0;
    const timer = {
        dataset: { elapsed: "299", min: "300", target: "900" },
        closest: () => ({ querySelector: () => button }),
        get textContent() { return message; },
        set textContent(value) {
            message = value;
            announcements += 1;
        }
    };
    runScript("review_timer.js", {
        Date: { now: () => now },
        document: { getElementById: () => timer },
        setTimeout: schedule,
        setInterval: (callback, delay) => schedule(callback, delay, true)
    });

    assert.equal(button.disabled, true);
    assert.match(timer.textContent, /Post available/);
    advance(999);
    assert.equal(button.disabled, true);
    assert.equal(announcements, 1);
    advance(1);
    assert.equal(button.disabled, false);
    assert.match(timer.textContent, /15-minute target/);
    assert.equal(announcements, 2);

    advance(15000);
    assert.equal(announcements, 2);
    advance(585000);
    assert.match(timer.textContent, /15-minute target reached/);
});

test("upload controls describe the size error only while it applies", () => {
    const limit = 2 * 1024 * 1024;
    const form = eventTarget();
    const warning = { id: "file-too-big", hidden: true };
    const attributes = new Map([["aria-describedby", "resume-file-note"]]);
    const file = eventTarget({
        dataset: { maxBytes: String(limit) },
        files: [],
        form,
        getAttribute(name) { return attributes.get(name) ?? null; },
        setAttribute(name, value) { attributes.set(name, String(value)); }
    });
    Object.defineProperty(file, "value", {
        set(value) {
            assert.equal(value, "");
            this.files = [];
        }
    });
    const upload = eventTarget({ checked: true });
    const paste = eventTarget({ checked: false });
    const window = eventTarget();
    const controls = { "resume_file": file, "file-too-big": warning, "mode-upload": upload, "mode-paste": paste };
    runScript("upload_limit.js", { document: { getElementById: id => controls[id] }, window });
    assert.equal(warning.hidden, true);
    assert.equal(file.getAttribute("aria-describedby"), "resume-file-note");

    file.files = [{ size: limit + 1 }];
    file.dispatch("change");
    assert.equal(warning.hidden, false);
    assert.equal(file.files.length, 0);
    assert.equal(file.getAttribute("aria-describedby"), "resume-file-note file-too-big");

    file.files = [{ size: limit }];
    file.dispatch("change");
    assert.equal(warning.hidden, true);
    assert.equal(file.files.length, 1);
    assert.equal(file.getAttribute("aria-describedby"), "resume-file-note");

    // A restored file selection can reach submit without a change event.
    file.files = [{ size: limit + 1 }];
    let prevented = false;
    form.dispatch("submit", { preventDefault() { prevented = true; } });
    assert.equal(prevented, true);
    assert.equal(file.getAttribute("aria-describedby"), "resume-file-note file-too-big");

    paste.checked = true;
    paste.dispatch("change");
    assert.equal(file.disabled, true);
    assert.equal(warning.hidden, true);
    assert.equal(file.getAttribute("aria-describedby"), "resume-file-note");
    paste.checked = false;
    window.dispatch("pageshow");
    assert.equal(file.disabled, false);
    assert.equal(file.getAttribute("aria-describedby"), "resume-file-note");
});
