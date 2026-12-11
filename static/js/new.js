const postForm = document.getElementById("post-form");
const postError = document.getElementById("post-error");
const submit = postForm.querySelector("button");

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
