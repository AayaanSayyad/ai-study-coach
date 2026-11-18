// Runs on Canvas pages. Because it runs inside canvas.ucsd.edu, it can use the
// student's normal Canvas login to read their classes and course files,
// then hands that info to the panel.

// Canvas sometimes starts its JSON with "while(1);" as a security measure
async function canvasGet(path) {
  const res = await fetch(path, { headers: { Accept: "application/json" } });
  const text = (await res.text()).replace(/^while\(1\);/, "");
  return { ok: res.ok, status: res.status, data: res.ok ? JSON.parse(text) : null, link: res.headers.get("Link") };
}

// Follow Canvas's "next page" links until we have everything
async function canvasGetAll(path) {
  let url = path;
  const all = [];
  while (url) {
    const r = await canvasGet(url);
    if (!r.ok) return { ok: false, status: r.status, data: all };
    all.push(...r.data);
    const next = (r.link || "").match(/<([^>]+)>;\s*rel="next"/);
    url = next ? next[1] : null;
  }
  return { ok: true, data: all };
}

// PDFs, PowerPoint slides (.pptx), and Word files (.docx)
function isSupported(file) {
  return /\.(pdf|pptx|docx)$/i.test(file.display_name || "");
}

function simplify(file) {
  return { id: file.id, name: file.display_name, url: file.url, size: file.size, updated_at: file.updated_at };
}

// List every supported file in a course. Uses the Files page, or Modules if Files is hidden.
async function listCourseFiles(courseId) {
  const files = await canvasGetAll(`/api/v1/courses/${courseId}/files?per_page=100`);
  if (files.ok) {
    return { source: "files", files: files.data.filter(isSupported).map(simplify) };
  }

  // Files page is hidden: look for files linked inside Modules instead
  const modules = await canvasGetAll(`/api/v1/courses/${courseId}/modules?include[]=items&per_page=50`);
  if (!modules.ok) {
    return { error: "Canvas didn't share this course's files or modules." };
  }
  const fileIds = new Set();
  for (const mod of modules.data) {
    for (const item of mod.items || []) {
      if (item.type === "File" && item.content_id) fileIds.add(item.content_id);
    }
  }
  const found = [];
  for (const id of fileIds) {
    const r = await canvasGet(`/api/v1/courses/${courseId}/files/${id}`);
    if (r.ok && isSupported(r.data)) found.push(simplify(r.data));
  }
  return { source: "modules", files: found };
}

// The panel asks for a course's file list through this message
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (msg && msg.type === "listCourseFiles") {
    listCourseFiles(msg.courseId)
      .then(reply)
      .catch(() => reply({ error: "Couldn't read files from Canvas." }));
    return true; // we'll reply after the async work
  }
});

// On every Canvas page load: note which course is open and save the class list
(async () => {
  const m = location.pathname.match(/^\/courses\/(\d+)/);
  chrome.storage.local.set({ canvasOpenCourse: m ? m[1] : null });

  try {
    const r = await canvasGet("/api/v1/courses?enrollment_state=active&per_page=100");
    if (!r.ok) return;
    const courses = r.data.map((c) => ({
      id: c.id,
      name: c.name,
      course_code: c.course_code,
      access_restricted_by_date: c.access_restricted_by_date,
    }));
    chrome.storage.local.set({ canvasCourses: courses, canvasCoursesAt: Date.now() });
  } catch (e) {
    // Not logged in or Canvas is down; the panel will show a note
  }
})();
