import os

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import FileResponse, PlainTextResponse

from . import api, files
from .logger import logger

mcp = FastMCP("moodle-mcp", dependencies=["glom", "requests"])


@mcp.custom_route("/files/{key:path}", methods=["GET"])
async def download_file(request: Request):
    """Serve a download-area file when its signed URL is valid (see files.py)."""
    try:
        expires_at = int(request.query_params.get("exp", "0"))
    except ValueError:
        expires_at = 0
    resolved = files.resolve(
        request.path_params["key"], expires_at, request.query_params.get("sig", "")
    )
    if resolved is None:
        return PlainTextResponse("Not found or link expired", status_code=404)
    return FileResponse(
        resolved.path, media_type=resolved.content_type, filename=resolved.filename
    )


@mcp.tool()
def get_upcoming_events() -> list[api.UpcomingEvent]:
    """Get upcoming events from moodle"""
    return api.get_upcoming_events()


@mcp.tool()
def get_my_courses() -> list[api.Course]:
    """Get all courses the current user is enrolled in"""
    return api.get_my_courses()


@mcp.tool()
def get_course_content(courseid: int) -> list[api.CourseSection]:
    """Get sections and modules for a specific course by its ID"""
    return api.get_course_content(courseid)


@mcp.tool()
def get_assignments(courseids: list[int] | None = None) -> list[api.Assignment]:
    """Get assignments for courses. Optionally filter by course IDs. Returns all enrolled courses' assignments if no course IDs are provided."""
    return api.get_assignments(courseids)


@mcp.tool()
def get_assignment_status(assignid: int) -> api.AssignmentStatus:
    """Get submission and grading status for a specific assignment by its ID"""
    return api.get_assignment_status(assignid)


@mcp.tool()
def get_upcoming_deadlines() -> list[api.UpcomingDeadline]:
    """Get upcoming assignment deadlines across all courses, sorted by due date"""
    return api.get_upcoming_deadlines()


@mcp.tool()
def get_grades(courseid: int | None = None) -> list[api.CourseGrade] | list[api.GradeItem]:
    """Get grade overview for all courses, or detailed grades for a specific course if courseid is provided"""
    return api.get_grades(courseid)


@mcp.tool()
def search_course_materials(query: str) -> list[api.SearchResult]:
    """Search across all course materials by query string"""
    return api.search_course_materials(query)


@mcp.tool()
def semester_dashboard() -> api.SemesterDashboard:
    """Get an aggregated overview combining courses, upcoming deadlines, and grades"""
    return api.semester_dashboard()


@mcp.tool()
def get_actionable_tasks() -> list[api.ActionableTask]:
    """Returns prioritized list of tasks needing action, sorted by urgency (overdue first)"""
    return api.get_actionable_tasks()


@mcp.tool()
def get_overdue_assignments() -> list[api.OverdueAssignment]:
    """Returns assignments past due date that are unsubmitted, sorted by most overdue first"""
    return api.get_overdue_assignments()


@mcp.tool()
def get_recent_activity(since: int | None = None) -> list[api.RecentActivity]:
    """Returns recent activity/updates across courses. Optionally specify 'since' as Unix timestamp (defaults to 7 days ago)"""
    return api.get_recent_activity(since)


@mcp.tool()
def get_course_announcements(courseid: int | None = None) -> list[api.CourseAnnouncement]:
    """Gets announcements from course news forums. Optionally filter by course ID"""
    return api.get_course_announcements(courseid)


@mcp.tool()
def get_course_health(courseid: int) -> api.CourseHealth:
    """Overall health check for a course: progress, grades, unsubmitted/overdue counts"""
    return api.get_course_health(courseid)


@mcp.tool()
def get_course_progress(courseid: int | None = None) -> list[api.CourseProgress]:
    """Progress/completion for courses. Optionally specify a course ID, or get all courses"""
    return api.get_course_progress(courseid)


@mcp.tool()
def get_study_load() -> api.StudyLoad:
    """Study load analysis showing assignment distribution by week, identifying heavy weeks"""
    return api.get_study_load()


@mcp.tool()
def daily_briefing() -> api.DailyBriefing:
    """Aggregated daily summary: overdue count, today's deadlines, recent grades, upcoming events, actionable tasks"""
    return api.daily_briefing()


@mcp.tool()
def weekly_review() -> api.WeeklyReview:
    """Aggregated weekly summary: submitted/graded counts, upcoming deadlines, overdue count, progress"""
    return api.weekly_review()


@mcp.tool()
def ask_moodle(question: str) -> api.MoodleAnswer:
    """Ask a natural language question about your Moodle data. Routes to the right data sources based on your question"""
    return api.ask_moodle(question)


@mcp.tool()
def analyze_assignment(assignid: int) -> api.AssignmentAnalysis:
    """Comprehensive analysis of an assignment: status, requirements, materials count, course progress, and deadline info"""
    return api.analyze_assignment(assignid)


@mcp.tool()
def extract_assignment_requirements(assignid: int) -> api.AssignmentRequirements:
    """Extract and structure requirements, deliverables, constraints, and evaluation criteria from an assignment description"""
    return api.extract_assignment_requirements(assignid)


@mcp.tool()
def get_course_file(fileurl: str, dest_filename: str | None = None) -> api.CourseFile:
    """Download a course file from Moodle (read-only) and return a short-lived
    download URL.

    Pass a file URL from get_course_content (contents[].fileurl, paths under
    /webservice/pluginfile.php/). Optionally pass dest_filename to override the
    saved filename. The returned URL is served by this MCP and needs the same
    `Authorization: Bearer <MCP_TOKEN>` header as the MCP endpoint itself;
    fetch it with: curl -H "Authorization: Bearer $MCP_TOKEN" -o <file> <url>"""
    return api.get_course_file(fileurl, dest_filename)


@mcp.tool()
def get_course_files(courseid: int, max_files: int = 50) -> api.CourseFiles:
    """Download every file of a course (read-only, deduplicated) and return
    short-lived download URLs.

    Each entry has the same fields as get_course_file, including
    `download_path` (use it with get_download_url or delete_download) and
    `download_url`. `max_files` caps how many are downloaded (default 50);
    `skipped` counts the rest, and a per-file failure does not abort the batch
    (it is reported in `failed`). Fetch each URL with the same
    `Authorization: Bearer <MCP_TOKEN>` header as the MCP endpoint."""
    return api.get_course_files(courseid, max_files)


@mcp.tool()
def get_download_url(path: str) -> files.DownloadLink:
    """Get a short-lived download URL for a file already in the shared downloads
    folder.

    Use it for files left there by other MCP servers (for example Google Drive's
    downloadFile with localPath=/downloads/<name>) or copied in by hand. `path`
    is relative to the downloads folder (no leading slash). The URL needs the
    same `Authorization: Bearer <MCP_TOKEN>` header as the MCP endpoint:
    curl -H "Authorization: Bearer $MCP_TOKEN" -o <file> <url>"""
    info = files.describe(path)
    if info is None:
        raise ValueError(f"no such file in the downloads folder: {path}")
    download_url, expires_at = files.signed_url(path)
    return {
        "path": path,
        "filename": info.filename,
        "size_bytes": info.size_bytes,
        "content_type": info.content_type,
        "download_url": download_url,
        "expires_at": expires_at,
    }


@mcp.tool()
def list_downloads() -> list[files.DownloadEntry]:
    """List the files in the shared downloads folder, newest first.

    Each entry has `path` (relative key), `filename`, `size_bytes`,
    `content_type` and `modified_at`. Use `path` with get_download_url or
    delete_download."""
    return files.list_files()


@mcp.tool()
def delete_download(path: str) -> bool:
    """Delete a file from the shared downloads folder.

    `path` is the relative key shown by list_downloads or download_path.
    Already-issued download URLs stop working. Returns False if the file does
    not exist."""
    return files.delete(path)


@mcp.tool()
def find_relevant_materials(assignid: int) -> api.RelevantMaterials:
    """Find course content and search results relevant to a specific assignment, ranked by relevance"""
    return api.find_relevant_materials(assignid)


@mcp.tool()
def decompose_task(assignid: int) -> api.TaskDecomposition:
    """Break down an assignment into subtasks with estimated effort, dependencies, and critical path"""
    return api.decompose_task(assignid)


@mcp.tool()
def create_implementation_plan(assignid: int) -> api.ImplementationPlan:
    """Create a step-by-step implementation plan for completing an assignment, with timeline, resources, milestones, and risk factors"""
    return api.create_implementation_plan(assignid)


def main():
    transport = os.getenv("MOODLE_MCP_TRANSPORT", "stdio").lower()
    logger.info(f"Starting moodle-mcp server ({transport})")
    if transport in ("http", "streamable-http", "streamable_http"):
        mcp.settings.host = os.getenv("MOODLE_MCP_HOST", "0.0.0.0")
        mcp.settings.port = int(os.getenv("MOODLE_MCP_PORT", "8096"))
        mcp.settings.streamable_http_path = "/mcp"
        # The Caddy gateway forwards the public Host header; auth is handled there.
        mcp.settings.transport_security = TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        )
        mcp.run(transport="streamable-http")
    else:
        mcp.run()