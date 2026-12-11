async function loadPosts() {
  const list = document.getElementById("post-list");
  try {
    const { posts } = await fetchJSON("/api/posts");
    if (posts.length === 0) {
      const empty = document.createElement("li");
      empty.textContent = "아직 게시글이 없습니다";
      list.append(empty);
      return;
    }

    for (const post of posts) {
      const row = document.createElement("li");
      const title = document.createElement("a");
      title.href = `/posts/${post.id}`;
      title.textContent = post.title;

      const meta = document.createElement("span");
      meta.className = "meta";
      meta.textContent = ` · ${post.author} · ${post.tags.join(", ") || "태그 없음"} · ${post.created_at}`;
      row.append(title, meta);
      list.append(row);
    }
  } catch (error) {
    const message = document.createElement("li");
    message.textContent = error.message;
    list.append(message);
  }
}

loadPosts();
