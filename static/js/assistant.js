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
