def post_to_document(post: dict) -> dict:
    post_id = post["id"]
    title = post["title"]
    tags = post["tags"]
    header = f"제목: {title}\n태그: {', '.join(tags)}"
    content = f"본문:\n{post['body']}"
    if post["comments"]:
        comment_lines = [f"- {comment['author']}: {comment['body']}" for comment in post["comments"]]
        content += "\n\n댓글:\n" + "\n".join(comment_lines)

    return {
        "post_id": post_id,
        "header": header,
        "content": content,
        "text": header + "\n\n" + content,
        "metadata": {
            "post_id": post_id,
            "title": title,
            "tags": tags,
            "created_at": post["created_at"],
        },
    }


def chunk_text(text: str, size: int = 500, overlap: int = 100) -> list[str]:
    if overlap < 0 or overlap + 2 >= size:
        raise ValueError("overlap은 0 이상이며 size - 2보다 작아야 합니다")
    if not text.strip():
        return []
    if len(text) <= size:
        return [text]

    paragraphs = [paragraph for paragraph in text.split("\n\n") if paragraph.strip()]
    piece_size = size - overlap - 2
    units = [
        (paragraph[start:start + piece_size], paragraph_index)
        for paragraph_index, paragraph in enumerate(paragraphs)
        for start in range(0, len(paragraph), piece_size)
    ]

    chunks = []
    current = ""
    last_paragraph = None
    for unit, paragraph_index in units:
        separator = "" if paragraph_index == last_paragraph else "\n\n"
        candidate = current + separator + unit if current else unit
        if len(candidate) <= size:
            current = candidate
        else:
            chunks.append(current)
            tail = current[-overlap:] if overlap > 0 else ""
            current = tail + separator + unit if tail else unit
        last_paragraph = paragraph_index
    chunks.append(current)
    return chunks


def build_chunks(posts: list[dict], size: int = 500, overlap: int = 100) -> list[dict]:
    chunks = []
    for post in posts:
        document = post_to_document(post)
        for index, piece in enumerate(chunk_text(document["content"], size, overlap)):
            chunks.append({
                "chunk_id": f"{document['post_id']}-{index}",
                "text": document["header"] + "\n\n" + piece,
                "metadata": document["metadata"],
            })
    return chunks
