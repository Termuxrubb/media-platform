
export async function onRequestGet() {
  return new Response(
    JSON.stringify({
      success: true,
      service: "Media Platform API",
      status: "online"
    }),
    {
      headers: {
        "Content-Type": "application/json",
        "Access-Control-Allow-Origin": "*"
      }
    }
  );
}
