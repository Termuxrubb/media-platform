
export async function onRequestGet(context) {
  const url = new URL(context.request.url);
  const mediaUrl = url.searchParams.get("url");

  if (!mediaUrl) {
    return Response.json(
      { success: false, error: "Video URL is required" },
      { status: 400 }
    );
  }

  let parsed;

  try {
    parsed = new URL(mediaUrl);
  } catch {
    return Response.json(
      { success: false, error: "Invalid URL" },
      { status: 400 }
    );
  }

  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
    return Response.json(
      { success: false, error: "Only HTTP and HTTPS URLs are supported" },
      { status: 400 }
    );
  }

  return Response.json({
    success: true,
    message: "URL received. Media metadata service is not configured yet.",
    title: null,
    thumb: null,
    duration: null,
    uploader: null,
    options: []
  });
}
