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

test("the review timer unlocks the button and announces the target", () => {
    let now = 10000;
    let tick;
    const button = {};
    const timer = {
        dataset: { elapsed: "299", min: "300", target: "900" },
        closest: () => ({ querySelector: () => button })
    };
    runScript("review_timer.js", {
        Date: { now: () => now },
        document: { getElementById: () => timer },
        setInterval: callback => { tick = callback; }
    });

    assert.equal(button.disabled, true);
    assert.match(timer.textContent, /Post available/);
    now += 1000;
    tick();
    assert.equal(button.disabled, false);
    assert.match(timer.textContent, /15-minute target/);

    now += 600000;
    tick();
    assert.match(timer.textContent, /15-minute target reached/);
});

test("upload controls reject oversized files and preserve the paste mode", () => {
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

    file.files = [{ size: limit }];
    file.dispatch("change");
    assert.equal(warning.hidden, true);
    assert.equal(file.files.length, 1);

    file.files = [{ size: limit + 1 }];
    file.dispatch("change");
    assert.equal(warning.hidden, false);
    assert.equal(file.files.length, 0);

    // A restored file selection can reach submit without a change event.
    file.files = [{ size: limit + 1 }];
    let prevented = false;
    form.dispatch("submit", { preventDefault() { prevented = true; } });
    assert.equal(prevented, true);

    paste.checked = true;
    paste.dispatch("change");
    assert.equal(file.disabled, true);
    assert.equal(warning.hidden, true);
    paste.checked = false;
    window.dispatch("pageshow");
    assert.equal(file.disabled, false);
});
