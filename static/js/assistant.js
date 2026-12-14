const questionInput = document.getElementById("assistant-question");
const askButton = document.getElementById("ask-btn");
const answer = document.getElementById("assistant-answer");
const sources = document.getElementById("assistant-sources");
const askError = document.getElementById("assistant-error");

askButton.addEventListener("click", async () => {
  askButton.disabled = true;
  answer.classList.remove("meta");
  answer.textContent = "답변을 준비하고 있습니다…";
  sources.textContent = "";
  askError.textContent = "";

  try {
    const data = await fetchJSON("/api/rag/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: questionInput.value }),
    });

    answer.classList.toggle("meta", data.insufficient);
    answer.textContent = data.answer;

    for (const source of data.sources) {
      const row = document.createElement("li");
      const link = document.createElement("a");
      link.href = `/posts/${source.post_id}`;
      link.textContent = `#${source.post_id} ${source.title}`;
      const score = document.createElement("div");
      score.className = "meta";
      score.textContent = `점수 ${source.score.toFixed(3)}`;
      row.append(link, score);
      sources.append(row);
    }
  } catch (error) {
    answer.textContent = "";
    askError.textContent = error.message;
  } finally {
    askButton.disabled = false;
  }
});

const agentButton = document.getElementById("agent-btn");
const agentPostId = document.getElementById("agent-post-id");
const agentDraft = document.getElementById("agent-draft");
const agentIntent = document.getElementById("agent-intent");
const agentTools = document.getElementById("agent-tools");
const agentFailures = document.getElementById("agent-failures");
const agentSteps = document.getElementById("agent-steps");

// Agent 요청 본문을 만든다 (빈 선택 칸은 보내지 않는다)
function agentBody() {
  const body = { request: questionInput.value };
  const postId = agentPostId.value.trim();
  if (postId) {
    body.post_id = Number(postId);
  }
  if (agentDraft.value.trim()) {
    body.draft = { body: agentDraft.value };
  }
  return body;
}

// 결과의 글 목록(참고 글 · 후보 · 관련 글)을 목록에 그린다
function showPostLinks(posts) {
  for (const item of posts) {
    const id = item.post_id ?? item.id;
    const row = document.createElement("li");
    const link = document.createElement("a");
    link.href = `/posts/${id}`;
    link.textContent = `#${id} ${item.title}`;
    row.append(link);
    if (typeof item.score === "number") {
      const score = document.createElement("div");
      score.className = "meta";
      score.textContent = `점수 ${item.score.toFixed(3)}`;
      row.append(score);
    }
    sources.append(row);
  }
}

agentButton.addEventListener("click", async () => {
  agentButton.disabled = true;
  answer.classList.remove("meta");
  answer.textContent = "Agent 가 작업하고 있습니다…";
  sources.textContent = "";
  askError.textContent = "";
  agentIntent.textContent = "";
  agentTools.textContent = "";
  agentFailures.textContent = "";
  agentSteps.textContent = "";

  try {
    const data = await fetchJSON("/api/agent/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(agentBody()),
    });
    answer.textContent = data.answer;
    showPostLinks(data.result.sources ?? data.result.candidates ?? data.result.related_posts ?? []);
    agentIntent.textContent = `요청 유형 : ${data.intent} (분류 방법 : ${data.route_source})`;
    agentTools.textContent = `사용한 tool : ${data.tools_used.join(", ") || "없음"}`;
    agentFailures.textContent = data.failures.length ? `실패한 단계 : ${data.failures.join(" / ")}` : "";
    for (const step of data.steps) {
      const row = document.createElement("li");
      row.textContent = `${step.tool} ${step.ok ? "성공" : "실패"} : ${step.summary ?? ""}`;
      agentSteps.append(row);
    }
  } catch (error) {
    answer.textContent = "";
    askError.textContent = error.message;
  } finally {
    agentButton.disabled = false;
  }
});
