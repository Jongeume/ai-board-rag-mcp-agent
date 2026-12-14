const postForm = document.getElementById("post-form");
const postError = document.getElementById("post-error");
const submit = postForm.querySelector("button[type=submit]");

postForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  postError.textContent = "";
  submit.disabled = true;
  try {
    const post = await fetchJSON("/api/posts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(new FormData(postForm))),
    });
    window.location.assign(`/posts/${post.id}`);
  } catch (error) {
    postError.textContent = error.message;
    submit.disabled = false;
  }
});

const checkButton = document.getElementById("ai-check-btn");
const checkPanel = document.getElementById("ai-check-panel");
const checkError = document.getElementById("ai-check-error");
const checkDuplicate = document.getElementById("ai-check-duplicate");
const checkRelated = document.getElementById("ai-check-related");
const checkRecommendation = document.getElementById("ai-check-recommendation");
const checkTitle = document.getElementById("ai-check-title");
const checkTags = document.getElementById("ai-check-tags");
const checkTools = document.getElementById("ai-check-tools");
const checkFailures = document.getElementById("ai-check-failures");
const applyTitleButton = document.getElementById("apply-title-btn");
const applyTagsButton = document.getElementById("apply-tags-btn");

// 폼 값을 읽어 초안 객체로 만든다
function readDraft() {
  const tags = postForm.elements.tags.value.split(",").map((tag) => tag.trim()).filter(Boolean);
  return { title: postForm.elements.title.value, body: postForm.elements.body.value, tags };
}

// 점검 결과를 패널에 그린다 (사용자 데이터는 textContent 로만)
function showCheck(data) {
  const result = data.result;
  checkDuplicate.textContent = result.duplicate
    ? `중복 가능성 : ${result.duplicate.level} (점수 ${Number(result.duplicate.top_score).toFixed(3)})`
    : "중복 점검을 하지 못했습니다";
  if (result.pending_index_count > 0) {
    checkDuplicate.textContent += ` · 아직 색인 중인 글 ${result.pending_index_count}개`;
  }
  if (result.failed_index_count > 0) {
    checkDuplicate.textContent += ` · 색인 실패 ${result.failed_index_count}개`;
  }

  checkRelated.textContent = "";
  for (const related of result.related_posts ?? []) {
    const row = document.createElement("li");
    const link = document.createElement("a");
    link.href = `/posts/${related.post_id}`;
    link.textContent = `#${related.post_id} ${related.title}`;
    const meta = document.createElement("div");
    meta.className = "meta";
    meta.textContent = `점수 ${Number(related.score).toFixed(3)}` +
      (related.comment_count == null ? "" : ` · 댓글 ${related.comment_count}개`);
    row.append(link, meta);
    checkRelated.append(row);
  }

  if (result.recommendation === null) {
    checkRecommendation.textContent = "제안 : 중복 점검을 하지 못해 제안할 수 없습니다";
  } else if (result.recommendation === "comment") {
    checkRecommendation.textContent = `제안 : 새 글 대신 #${result.target_post_id} 에 댓글을 남겨 보세요`;
  } else {
    checkRecommendation.textContent = "제안 : 새 글로 올려도 됩니다";
  }
  checkTitle.textContent = result.improved_title ?? "";
  checkTags.textContent = (result.suggested_tags ?? []).join(", ");
  applyTitleButton.disabled = !checkTitle.textContent;
  applyTagsButton.disabled = !checkTags.textContent;
  checkTools.textContent = `사용한 tool : ${data.tools_used.join(", ") || "없음"}`;
  checkFailures.textContent = data.failures.length ? `실패한 단계 : ${data.failures.join(" / ")}` : "";
  checkPanel.hidden = false;
}

checkButton.addEventListener("click", async () => {
  checkButton.disabled = true;
  for (const item of [checkError, checkDuplicate, checkRelated, checkRecommendation, checkTitle, checkTags, checkTools, checkFailures]) {
    item.textContent = "";
  }
  applyTitleButton.disabled = true;
  applyTagsButton.disabled = true;
  checkPanel.hidden = true;
  try {
    const data = await fetchJSON("/api/agent/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ request: "이 초안을 점검해줘", mode: "check", draft: readDraft() }),
    });
    showCheck(data);
  } catch (error) {
    checkError.textContent = error.message;
    checkPanel.hidden = false;
  } finally {
    checkButton.disabled = false;
  }
});

applyTitleButton.addEventListener("click", () => {
  if (checkTitle.textContent) {
    postForm.elements.title.value = checkTitle.textContent;
  }
});

applyTagsButton.addEventListener("click", () => {
  if (checkTags.textContent) {
    postForm.elements.tags.value = checkTags.textContent;
  }
});
