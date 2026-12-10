import { Config } from "@remotion/cli/config";

Config.setEntryPoint("./src/index.jsx");

// Instagram Reels defaults
Config.setVideoImageFormat("jpeg");
Config.setJpegQuality(95);
Config.setCodec("h264");
Config.setCrf(18);
Config.setPixelFormat("yuv420p");
Config.setScale(1);
