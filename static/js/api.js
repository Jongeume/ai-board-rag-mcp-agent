async function fetchJSON(url, options) {
  let response;
  try {
    response = await fetch(url, options);
  } catch {
    throw new Error("서버에 연결할 수 없습니다");
  }

  const unreadable = `서버 응답을 읽을 수 없습니다 (HTTP ${response.status})`;
  let data;
  try {
    data = await response.json();
  } catch {
    throw new Error(unreadable);
  }
  if (!response.ok) {
    throw new Error(data?.error ?? unreadable);
  }
  return data;
}
