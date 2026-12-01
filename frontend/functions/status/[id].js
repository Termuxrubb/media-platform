
export async function onRequestGet({ params }) {
  const id = params.id;

  if (!id) {
    return Response.json(
      { success: false, error: "Job ID required" },
      { status: 400 }
    );
  }

  return Response.json({
    success: false,
    id,
    status: "not_configured",
    message: "Download job backend is not connected yet."
  });
}
