import { Config } from "@remotion/cli/config";

Config.setEntryPoint("./src/index.jsx");

// Instagram Reels defaults
Config.setVideoImageFormat("jpeg");
Config.setJpegQuality(95);
Config.setCodec("h264");
Config.setCrf(18);
Config.setPixelFormat("yuv420p");
Config.setScale(1);

// Studio's visual editing (≥ 4.0.487: sequence inspector, timeline editing, live effect editing) is off:
// src/ is kept read-only on purpose, and since 4.0.54x its effect editing keys every <Video> by the
// source line that created it — the kit's Shot draws every take from one line, so the playing shot and
// the premounted next one fought over their effects ("Maximum update depth exceeded" in preview).
Config.setInteractivityEnabled(false);
