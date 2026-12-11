const postId = window.location.pathname.split("/").pop();
const postUrl = `/api/posts/${postId}`;
const postTitle = document.getElementById("post-title");
const commentList = document.getElementById("comment-list");
const commentForm = document.getElementById("comment-form");
const commentError = document.getElementById("comment-error");
const summaryButton = document.getElementById("summary-btn");
const summaryResult = document.getElementById("summary-result");

function renderComments(comments) {
  commentList.textContent = "";
  if (comments.length === 0) {
    const empty = document.createElement("li");
    empty.textContent = "댓글이 없습니다";
    commentList.append(empty);
    return;
  }

  for (const comment of comments) {
    const row = document.createElement("li");
    const meta = document.createElement("div");
    meta.className = "meta";
    meta.textContent = `${comment.author} · ${comment.created_at}`;
    const body = document.createElement("div");
    body.className = "preserve-lines";
    body.textContent = comment.body;
    row.append(meta, body);
    commentList.append(row);
  }
}

async function loadPost() {
  let post;
  try {
    post = await fetchJSON(postUrl);
  } catch (error) {
    postTitle.textContent = error.message;
    return;
  }

  postTitle.textContent = post.title;
  document.getElementById("post-meta").textContent = `${post.author} · ${post.created_at}`;
  document.getElementById("post-tags").textContent = post.tags.join(", ");
  document.getElementById("post-body").textContent = post.body;
  renderComments(post.comments);
  document.getElementById("post-content").hidden = false;

  const submit = commentForm.querySelector("button");
  commentForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    commentError.textContent = "";
    submit.disabled = true;
    try {
      const comment = await fetchJSON(`${postUrl}/comments`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(Object.fromEntries(new FormData(commentForm))),
      });
      post.comments.push(comment);
      renderComments(post.comments);
      commentForm.reset();
    } catch (error) {
      commentError.textContent = error.message;
    } finally {
      submit.disabled = false;
    }
  });
}

summaryButton.addEventListener("click", async () => {
  summaryButton.disabled = true;
  summaryResult.textContent = "요약 중…";
  try {
    const data = await fetchJSON(`${postUrl}/summary`, { method: "POST" });
    summaryResult.textContent = data.summary;
  } catch (error) {
    summaryResult.textContent = error.message;
  } finally {
    summaryButton.disabled = false;
  }
});

loadPost();
