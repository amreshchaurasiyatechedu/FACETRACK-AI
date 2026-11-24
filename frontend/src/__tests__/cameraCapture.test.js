import { afterEach, describe, expect, it, vi } from "vitest";

import {
  attachCameraStream,
  captureCameraFrame,
  requestCameraStream,
} from "../cameraCapture";

function createStream() {
  return {
    active: true,
    getVideoTracks: () => [{ readyState: "live" }],
  };
}

function createVideo({
  readyState = 2,
  videoWidth = 1280,
  videoHeight = 720,
  paused = false,
  ended = false,
} = {}) {
  const video = document.createElement("video");
  Object.defineProperties(video, {
    readyState: { configurable: true, value: readyState },
    videoWidth: { configurable: true, value: videoWidth },
    videoHeight: { configurable: true, value: videoHeight },
    paused: { configurable: true, value: paused },
    ended: { configurable: true, value: ended },
    srcObject: { configurable: true, writable: true, value: createStream() },
    requestVideoFrameCallback: {
      configurable: true,
      value: (callback) => {
        callback();
        return 1;
      },
    },
    play: {
      configurable: true,
      value: vi.fn().mockResolvedValue(undefined),
    },
  });
  return video;
}

describe("camera capture", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("requests a front-facing camera at a preferred 1280x720 resolution", async () => {
    const stream = createStream();
    const getUserMedia = vi.fn().mockResolvedValue(stream);

    await expect(requestCameraStream({ getUserMedia })).resolves.toBe(stream);
    expect(getUserMedia).toHaveBeenCalledWith({
      video: {
        facingMode: { ideal: "user" },
        width: { ideal: 1280 },
        height: { ideal: 720 },
      },
      audio: false,
    });
  });

  it("falls back to supported camera constraints when the preferred mode is unsupported", async () => {
    const stream = createStream();
    const getUserMedia = vi.fn()
      .mockRejectedValueOnce({ name: "OverconstrainedError" })
      .mockResolvedValueOnce(stream);

    await expect(requestCameraStream({ getUserMedia })).resolves.toBe(stream);
    expect(getUserMedia).toHaveBeenNthCalledWith(2, {
      video: { facingMode: "user" },
      audio: false,
    });
  });

  it("does not mark a camera ready until metadata, playback and a valid frame are available", async () => {
    const video = createVideo({ readyState: 0 });
    const stream = createStream();
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({ drawImage: vi.fn() });
    vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation((callback) => {
      callback(new Blob(["ready frame"], { type: "image/jpeg" }));
    });
    const ready = attachCameraStream(video, stream);

    Object.defineProperties(video, {
      readyState: { configurable: true, value: 2 },
      videoWidth: { configurable: true, value: 1280 },
      videoHeight: { configurable: true, value: 720 },
      paused: { configurable: true, value: false },
    });
    video.dispatchEvent(new Event("loadedmetadata"));

    await expect(ready).resolves.toBeUndefined();
    expect(video.srcObject).toBe(stream);
    expect(video.play).toHaveBeenCalledTimes(1);
  });

  it("captures a non-empty JPEG from the live video element", async () => {
    const video = createVideo();
    const drawImage = vi.fn();
    const jpeg = new Blob(["captured camera frame"], { type: "image/jpeg" });
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({ drawImage });
    vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation((callback) => callback(jpeg));

    await expect(captureCameraFrame(video)).resolves.toBe(jpeg);
    expect(drawImage).toHaveBeenCalledWith(video, 0, 0, 1280, 720);
    expect(HTMLCanvasElement.prototype.toBlob).toHaveBeenCalledWith(expect.any(Function), "image/jpeg", 0.88);
  });

  it("rejects empty or non-JPEG canvas output instead of uploading it", async () => {
    const video = createVideo();
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({ drawImage: vi.fn() });
    const toBlob = vi.spyOn(HTMLCanvasElement.prototype, "toBlob");
    toBlob.mockImplementationOnce((callback) => callback(null));
    toBlob.mockImplementationOnce((callback) => callback(new Blob([], { type: "image/jpeg" })));
    toBlob.mockImplementationOnce((callback) => callback(new Blob(["frame"], { type: "image/png" })));

    await expect(captureCameraFrame(video)).rejects.toThrow(/could not encode a jpeg/i);
    await expect(captureCameraFrame(video)).rejects.toThrow(/could not encode a jpeg/i);
    await expect(captureCameraFrame(video)).rejects.toThrow(/could not encode a jpeg/i);
  });

  it("rejects capture until the video is actively decoding a supported-size frame", async () => {
    const notPlaying = createVideo({ paused: true });
    await expect(captureCameraFrame(notPlaying)).rejects.toThrow(/has not produced a usable frame/i);

    const lowResolution = createVideo({ videoWidth: 120, videoHeight: 120 });
    await expect(captureCameraFrame(lowResolution)).rejects.toThrow(/dimensions are outside the supported range/i);
  });
});
