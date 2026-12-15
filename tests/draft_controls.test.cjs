const assert = require("node:assert/strict");
const { test } = require("node:test");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { runInNewContext } = require("node:vm");

const source = readFileSync(join(__dirname, "..", "static", "resume_draft.js"), "utf8");

function page(storage, owner, state = "restore", initial = "") {
    const events = {};
    const notice = { hidden: true };
    const fields = {
        resume: { value: initial }, target_field: { value: "" }, feedback_request: { value: "" },
        content_format: { value: "plain" }, private: { value: "0" },
        input_mode: { value: "paste" }, resume_file: { files: [], disabled: false },
    };
    const listen = (name, handler) => { events[name] = handler; };
    const form = { dataset: { newResume: state }, elements: fields, addEventListener: listen };
    runInNewContext(source, {
        sessionStorage: storage,
        window: { addEventListener: listen },
        document: {
            body: { dataset: { draftOwner: owner }, hasAttribute: () => state === "published" },
            querySelector: () => ["restore", "response"].includes(state) ? form : null,
            getElementById: () => notice,
        },
    });
    return { fields, events, notice };
}

function storage() {
    const entries = new Map();
    return {
        setItem: (key, value) => entries.set(key, value),
        getItem: key => entries.get(key) ?? null,
        removeItem: key => entries.delete(key),
    };
}

test("Browse and return preserves an unpublished private draft until successful publication", () => {
    const tab = storage();
    const first = page(tab, "1");
    first.fields.resume.value = "My project";
    first.fields.private.value = "1";
    first.fields.target_field.value = "Finance";
    first.fields.feedback_request.value = "Check clarity";
    first.events.input();
    page(tab, "1", "browse");
    const restored = page(tab, "1");
    assert.equal(restored.fields.resume.value, "My project");
    assert.equal(restored.fields.target_field.value, "Finance");
    assert.equal(restored.fields.feedback_request.value, "Check clarity");
    assert.equal(restored.fields.private.value, "1");
    assert.match(restored.notice.textContent, /Unpublished draft restored/);
    restored.events.submit({defaultPrevented: false});
    const retry = page(tab, "1", "response", "Corrected import");
    assert.equal(retry.fields.resume.value, "Corrected import");
    assert.equal(page(tab, "1").fields.resume.value, "Corrected import");
    page(tab, "1", "published");
    assert.equal(page(tab, "1").fields.resume.value, "");
});

test("another member and logout both clear the previous draft", () => {
    for (const next of ["2", ""]) {
        const tab = storage();
        const first = page(tab, "1");
        first.fields.resume.value = "Personal";
        first.events.input();
        assert.equal(page(tab, next).fields.resume.value, "");
        assert.equal(page(tab, "1").fields.resume.value, "");
    }
});

test("blocked storage and unimported files warn on exit", () => {
    for (const blocked of [true, false]) {
        const tab = storage();
        if (blocked) tab.setItem = () => { throw new Error("unavailable"); };
        const draft = page(tab, "1");
        if (blocked) draft.fields.resume.value = "Unsaved";
        else draft.fields.resume_file.files = [{}];
        draft.events.change();
        let warned = false;
        const event = { preventDefault: () => { warned = true; } };
        draft.events.beforeunload(event);
        assert.equal(warned, true);
        warned = false;
        draft.events.submit({defaultPrevented: false});
        draft.events.beforeunload(event);
        assert.equal(warned, false);
    }
});
