/** Static export: the FastAPI server serves the built UI from one container. */
const nextConfig = {
  output: "export",
  images: { unoptimized: true },
  trailingSlash: true,
  // the static demo is hosted under an arbitrary path, so load assets relative to the page
  ...(process.env.NEXT_PUBLIC_DEMO === "1" ? { assetPrefix: "." } : {}),
};
export default nextConfig;
