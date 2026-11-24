import axios from "axios";

const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL || "/api/v1",
});

function logTimedRequest(config, status, startedAt) {
  if (!import.meta.env.DEV || startedAt == null) return;
  const url = `${config.baseURL || api.defaults.baseURL || ""}${config.url || ""}`;
  const endpoint = ["/attendance/dashboard", "/attendance/my-dashboard", "/admin/users/directory"]
    .find((path) => url.includes(path));
  if (!endpoint) return;
  const detail = {
    endpoint,
    method: (config.method || "get").toUpperCase(),
    status,
    duration_ms: Math.round(performance.now() - startedAt),
  };
  if (typeof status === "number" && status >= 400) {
    console.warn("[FaceTrack API timing]", detail);
  } else {
    console.info("[FaceTrack API timing]", detail);
  }
}

let refreshInProgress = false;
let refreshQueue = [];

function settleRefreshQueue(error, token = null) {
  refreshQueue.forEach(({ resolve, reject }) => (error ? reject(error) : resolve(token)));
  refreshQueue = [];
}

api.interceptors.request.use((config) => {
  const token = localStorage.getItem("facetrack_token");
  if (token) config.headers.Authorization = `Bearer ${token}`;
  config.__faceTrackStartedAt = performance.now();
  return config;
});

api.interceptors.response.use(
  (response) => {
    logTimedRequest(response.config, response.status, response.config.__faceTrackStartedAt);
    return response;
  },
  async (error) => {
    const original = error.config;
    if (original) {
      logTimedRequest(
        original,
        error.response?.status || error.code || "network_error",
        original.__faceTrackStartedAt,
      );
    }
    const refreshToken = localStorage.getItem("facetrack_refresh");
    if (error.response?.status !== 401 || !original || original._retried || !refreshToken || original.url?.includes("/auth/refresh")) {
      return Promise.reject(error);
    }
    if (refreshInProgress) {
      const token = await new Promise((resolve, reject) => refreshQueue.push({ resolve, reject }));
      original.headers.Authorization = `Bearer ${token}`;
      return api(original);
    }
    original._retried = true;
    refreshInProgress = true;
    try {
      const { data } = await axios.post(`${api.defaults.baseURL}/auth/refresh`, { refresh_token: refreshToken });
      localStorage.setItem("facetrack_token", data.access_token);
      localStorage.setItem("facetrack_refresh", data.refresh_token);
      settleRefreshQueue(null, data.access_token);
      original.headers.Authorization = `Bearer ${data.access_token}`;
      return api(original);
    } catch (refreshError) {
      settleRefreshQueue(refreshError);
      localStorage.removeItem("facetrack_token");
      localStorage.removeItem("facetrack_refresh");
      return Promise.reject(refreshError);
    } finally {
      refreshInProgress = false;
    }
  },
);

export default api;
