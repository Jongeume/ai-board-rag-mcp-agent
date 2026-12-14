const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function setupPage(fetchJSON) {
  const elements = new Map();
  function item(id) {
    if (!elements.has(id)) {
      elements.set(id, {
        textContent: "",
        disabled: false,
        addEventListener(event, handler) { this[event] = handler; },
      });
    }
    return elements.get(id);
  }
  const form = item("post-form");
  form.elements = { title: { value: "초안" }, body: { value: "원래 본문" }, tags: { value: "초안태그" } };
  form.querySelector = () => item("submit");

  const source = fs.readFileSync(path.join(__dirname, "../static/js/new.js"), "utf8");
  vm.runInNewContext(source, { document: { getElementById: item }, fetchJSON });
  return { item, form };
}

test("a pending or failed recheck makes both previous suggestions unavailable", async () => {
  let fetchResult = Promise.resolve({
    result: { improved_title: "이전 제안", suggested_tags: ["이전태그"] },
    tools_used: [],
    failures: [],
  });
  const { item, form } = setupPage(() => fetchResult);

  const check = item("ai-check-btn");
  const titleButton = item("apply-title-btn");
  const tagsButton = item("apply-tags-btn");
  await check.click();
  assert.equal(titleButton.disabled, false);
  assert.equal(tagsButton.disabled, false);
  titleButton.click();
  tagsButton.click();
  assert.equal(form.elements.title.value, "이전 제안");
  assert.equal(form.elements.tags.value, "이전태그");

  form.elements.title.value = "새 제목";
  form.elements.tags.value = "새 태그";
  form.elements.body.value = "새 본문";
  let rejectRecheck;
  fetchResult = new Promise((_, reject) => { rejectRecheck = reject; });
  const recheck = check.click();
  const pending = [titleButton.disabled, tagsButton.disabled, check.disabled];
  rejectRecheck(new Error("재점검 연결 실패"));
  await recheck;

  assert.deepEqual(pending, [true, true, true]);
  assert.equal(check.disabled, false);
  assert.equal(item("ai-check-error").textContent, "재점검 연결 실패");
  assert.equal(item("ai-check-title").textContent, "");
  assert.equal(item("ai-check-tags").textContent, "");
  assert.equal(titleButton.disabled, true);
  assert.equal(tagsButton.disabled, true);
  titleButton.click();
  tagsButton.click();
  assert.equal(form.elements.title.value, "새 제목");
  assert.equal(form.elements.tags.value, "새 태그");

  fetchResult = Promise.resolve({
    result: { duplicate: null, recommendation: null, improved_title: "새 제안", suggested_tags: [] },
    tools_used: [],
    failures: [],
  });
  await check.click();
  assert.equal(titleButton.disabled, false);
  assert.equal(tagsButton.disabled, true);
  assert.equal(item("ai-check-error").textContent, "");
  assert.equal(item("ai-check-recommendation").textContent, "제안 : 중복 점검을 하지 못해 제안할 수 없습니다");
});

test("the draft check displays failed steps and clears them when none remain", async () => {
  let failures = ["a", "b"];
  const { item } = setupPage(async () => ({ result: {}, tools_used: [], failures }));
  const check = item("ai-check-btn");
  const failureLine = item("ai-check-failures");

  await check.click();
  assert.equal(failureLine.textContent, "실패한 단계 : a / b");

  failures = [];
  await check.click();
  assert.equal(failureLine.textContent, "");
});

for (const pendingIndexCount of [3, 0, null]) {
  test(`the draft check displays pending indexing only for a positive count (${pendingIndexCount})`, async () => {
    const { item } = setupPage(async () => ({
      result: { duplicate: { level: "low", top_score: 0 }, pending_index_count: pendingIndexCount },
      tools_used: [],
      failures: [],
    }));

    await item("ai-check-btn").click();
    const text = item("ai-check-duplicate").textContent;
    if (pendingIndexCount === 3) {
      assert.match(text, / · 아직 색인 중인 글 3개$/);
    } else {
      assert.doesNotMatch(text, /아직 색인 중인 글/);
    }
  });
}

for (const [failedIndexCount, pendingIndexCount, suffix] of [
  [2, 0, " · 색인 실패 2개"],
  [2, 3, " · 아직 색인 중인 글 3개 · 색인 실패 2개"],
  [0, 0, ""],
  [null, 0, ""],
]) {
  test(`the draft check displays failed indexing only for a positive count (${failedIndexCount}, ${pendingIndexCount})`, async () => {
    const { item } = setupPage(async () => ({
      result: {
        duplicate: { level: "low", top_score: 0 },
        pending_index_count: pendingIndexCount,
        failed_index_count: failedIndexCount,
      },
      tools_used: [],
      failures: [],
    }));

    await item("ai-check-btn").click();
    assert.equal(item("ai-check-duplicate").textContent, `중복 가능성 : low (점수 0.000)${suffix}`);
  });
}
