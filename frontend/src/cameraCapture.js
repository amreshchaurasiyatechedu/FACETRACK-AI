const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
const MIN_FRAME_DIMENSION = 160;
const MAX_FRAME_DIMENSION = 4096;
const CAMERA_READY_TIMEOUT_MS = 10000;
const VIDEO_FRAME_TIMEOUT_MS = 1500;

const cameraConstraints = [
  {
    video: {
      facingMode: { ideal: "user" },
      width: { ideal: 1280 },
      height: { ideal: 720 },
    },
    audio: false,
  },
  { video: { facingMode: "user" }, audio: false },
  { video: true, audio: false },
];

function cameraError(code, message) {
  const error = new Error(message);
  error.code = code;
  return error;
}

export async function requestCameraStream(mediaDevices = navigator.mediaDevices) {
  if (!mediaDevices?.getUserMedia) {
    throw cameraError(
      "CAMERA_NOT_SUPPORTED",
      "Camera access requires a supported browser and a secure page (HTTPS or localhost).",
    );
  }

  for (let index = 0; index < cameraConstraints.length; index += 1) {
    try {
      return await mediaDevices.getUserMedia(cameraConstraints[index]);
    } catch (error) {
      const canRetry = ["OverconstrainedError", "ConstraintNotSatisfiedError", "TypeError"].includes(error?.name);
      if (!canRetry || index === cameraConstraints.length - 1) throw error;
    }
  }
  throw new Error("Could not start the camera.");
}

function assertLiveVideoTrack(stream) {
  const tracks = stream?.getVideoTracks?.() || [];
  if (stream?.active === false || !tracks.some((track) => track.readyState === "live")) {
    throw cameraError(
      "CAMERA_NOT_READY",
      "The camera stream is no longer active. Turn the camera on and try again.",
    );
  }
}

function hasVideoDimensions(video) {
  return video.videoWidth > 0 && video.videoHeight > 0;
}

function waitForVideoCondition(
  video,
  condition,
  message,
  timeoutMs = CAMERA_READY_TIMEOUT_MS,
  errorCode = "VIDEO_FRAME_UNAVAILABLE",
) {
  if (condition()) return Promise.resolve();

  return new Promise((resolve, reject) => {
    let timer;
    const cleanup = () => {
      window.clearTimeout(timer);
      ["loadedmetadata", "loadeddata", "canplay", "playing", "error"].forEach((event) => {
        video.removeEventListener(event, check);
      });
    };
    const check = () => {
      if (condition()) {
        cleanup();
        resolve();
      } else if (video.error) {
        cleanup();
        reject(cameraError("VIDEO_FRAME_UNAVAILABLE", "The browser could not decode frames from the camera."));
      }
    };

    ["loadedmetadata", "loadeddata", "canplay", "playing", "error"].forEach((event) => {
      video.addEventListener(event, check);
    });
    timer = window.setTimeout(() => {
      cleanup();
      reject(cameraError(errorCode, message));
    }, timeoutMs);
    check();
  });
}

function waitForPlay(video) {
  let timer;
  return Promise.race([
    video.play(),
    new Promise((_, reject) => {
      timer = window.setTimeout(
        () => reject(cameraError(
          "CAMERA_NOT_READY",
          "The camera preview did not start playing. Check the browser camera permission and try again.",
        )),
        CAMERA_READY_TIMEOUT_MS,
      );
    }),
  ]).finally(() => window.clearTimeout(timer));
}

async function waitForNextVideoFrame(video) {
  if (typeof video.requestVideoFrameCallback === "function") {
    await new Promise((resolve, reject) => {
      let timer;
      let callbackId;
      let frameReceived = false;
      callbackId = video.requestVideoFrameCallback(() => {
        frameReceived = true;
        window.clearTimeout(timer);
        resolve();
      });
      timer = window.setTimeout(() => {
        if (!frameReceived) {
          video.cancelVideoFrameCallback?.(callbackId);
          reject(cameraError("VIDEO_FRAME_UNAVAILABLE", "No live camera frame arrived. Check the camera and try again."));
        }
      }, VIDEO_FRAME_TIMEOUT_MS);
      if (frameReceived) window.clearTimeout(timer);
    });
    return;
  }

  await new Promise((resolve) => {
    const requestFrame = window.requestAnimationFrame || ((callback) => window.setTimeout(callback, 0));
    requestFrame(() => window.setTimeout(resolve, 50));
  });
}

export async function attachCameraStream(video, stream) {
  if (!video) throw cameraError("CAMERA_NOT_READY", "Camera preview is unavailable. Reload the page and try again.");
  assertLiveVideoTrack(stream);
  video.muted = true;
  video.playsInline = true;
  video.srcObject = stream;

  await waitForVideoCondition(
    video,
    () => video.readyState >= 1 && hasVideoDimensions(video),
    "The camera did not provide video metadata. Check the camera and try again.",
    CAMERA_READY_TIMEOUT_MS,
    "CAMERA_NOT_READY",
  );
  await waitForPlay(video);
  await waitForVideoCondition(
    video,
    () => !video.paused && !video.ended && video.readyState >= 2 && hasVideoDimensions(video),
    "The camera preview did not start producing frames. Check the camera and try again.",
    CAMERA_READY_TIMEOUT_MS,
    "VIDEO_FRAME_UNAVAILABLE",
  );
  await waitForNextVideoFrame(video);
  assertLiveVideoTrack(stream);
  await captureCameraFrame(video);
}

function assertCaptureReady(video) {
  if (!video) throw cameraError("CAMERA_NOT_READY", "Wait for the camera preview to become ready.");
  assertLiveVideoTrack(video.srcObject);
  if (video.paused || video.ended || video.readyState < 2 || !hasVideoDimensions(video)) {
    throw cameraError(
      "VIDEO_FRAME_UNAVAILABLE",
      "The camera has not produced a usable frame yet. Wait for the preview and try again.",
    );
  }

  const { videoWidth, videoHeight } = video;
  if (
    Math.min(videoWidth, videoHeight) < MIN_FRAME_DIMENSION
    || Math.max(videoWidth, videoHeight) > MAX_FRAME_DIMENSION
  ) {
    throw cameraError(
      "INVALID_IMAGE_DIMENSIONS",
      "The camera frame dimensions are outside the supported range. Adjust the camera and try again.",
    );
  }
}

export async function captureCameraFrame(video) {
  assertCaptureReady(video);
  await waitForNextVideoFrame(video);
  assertCaptureReady(video);

  const canvas = document.createElement("canvas");
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  const context = canvas.getContext("2d");
  if (!context) throw cameraError("IMAGE_CAPTURE_FAILED", "The browser could not prepare a camera frame.");
  context.drawImage(video, 0, 0, canvas.width, canvas.height);

  const image = await new Promise((resolve, reject) => {
    try {
      canvas.toBlob(resolve, "image/jpeg", 0.88);
    } catch (error) {
      reject(cameraError("IMAGE_CAPTURE_FAILED", error.message || "The browser could not capture a camera frame."));
    }
  });
  if (!image || image.size === 0 || image.type !== "image/jpeg") {
    throw cameraError(
      "IMAGE_CAPTURE_FAILED",
      "The browser could not encode a JPEG camera frame. Check the camera and try again.",
    );
  }
  if (image.size > MAX_IMAGE_BYTES) {
    throw cameraError(
      "IMAGE_TOO_LARGE",
      "The captured camera frame exceeds the upload limit. Reduce the camera resolution and try again.",
    );
  }
  return image;
}

export function cameraErrorMessage(error) {
  const cameraErrors = {
    NotAllowedError: "Camera access was denied. Allow camera permission and try again.",
    SecurityError: "Camera access requires HTTPS or localhost.",
    NotFoundError: "No camera was found. Connect a camera and try again.",
    NotReadableError: "The camera is busy in another app. Close it and try again.",
    AbortError: "The camera stopped unexpectedly. Turn it on and try again.",
    OverconstrainedError: "The camera does not support the requested video mode. Try another camera.",
    ConstraintNotSatisfiedError: "The camera does not support the requested video mode. Try another camera.",
  };
  return cameraErrors[error?.name] || error?.message || "Could not start the camera.";
}

export function cameraErrorCode(error) {
  const errorCodes = {
    NotAllowedError: "CAMERA_PERMISSION_DENIED",
    SecurityError: "CAMERA_SECURITY_ERROR",
    NotFoundError: "CAMERA_DEVICE_UNAVAILABLE",
    NotReadableError: "CAMERA_DEVICE_BUSY",
    AbortError: "CAMERA_ABORTED",
    OverconstrainedError: "CAMERA_CONSTRAINTS_UNSUPPORTED",
    ConstraintNotSatisfiedError: "CAMERA_CONSTRAINTS_UNSUPPORTED",
  };
  return error?.code || errorCodes[error?.name] || "CAMERA_INITIALIZATION_FAILED";
}
