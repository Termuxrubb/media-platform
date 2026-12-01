
export async function onRequestGet({ params }) {
  const id = params.id;

  if (!id) {
    return Response.json(
      { success: false, error: "File ID required" },
      { status: 400 }
    );
  }

  return Response.json(
    {
      success: false,
      id,
      status: "not_configured",
      message: "File storage backend is not connected yet."
    },
    { status: 501 }
  );
}
