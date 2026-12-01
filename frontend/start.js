
export async function onRequestPost() {
  return Response.json(
    {
      success: false,
      error: "Download backend is not configured yet."
    },
    { status: 501 }
  );
}

export async function onRequestGet() {
  return Response.json(
    {
      success: false,
      error: "Use POST to create a download job."
    },
    { status: 405 }
  );
}
