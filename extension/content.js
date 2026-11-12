// Runs on Canvas pages. Because it runs inside canvas.ucsd.edu, it can use the
// student's normal Canvas login to read their class list, then hands it to the panel.
(async () => {
  // Which course page is open right now (if any)
  const m = location.pathname.match(/^\/courses\/(\d+)/);
  chrome.storage.local.set({ canvasOpenCourse: m ? m[1] : null });

  try {
    const res = await fetch("/api/v1/courses?enrollment_state=active&per_page=100", {
      headers: { Accept: "application/json" },
    });
    if (!res.ok) return;
    // Canvas sometimes starts its JSON with "while(1);" as a security measure
    const text = (await res.text()).replace(/^while\(1\);/, "");
    const courses = JSON.parse(text).map((c) => ({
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
