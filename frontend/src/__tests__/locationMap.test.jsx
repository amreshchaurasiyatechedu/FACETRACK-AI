import { cleanup, render, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const { map } = vi.hoisted(() => ({
  map: {
    fitBounds: vi.fn(),
    setView: vi.fn(),
  },
}));

vi.mock("react-leaflet", () => ({
  Circle: () => null,
  MapContainer: ({ children }) => <div>{children}</div>,
  Marker: () => null,
  TileLayer: () => null,
  useMap: () => map,
}));

import LocationMap from "../LocationMap";

describe("authorized location map", () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("fits all authorized sites after they load", async () => {
    const sites = [
      { id: 1, latitude: 47.6, longitude: -122.3, radius_meters: 100, is_active: true },
      { id: 2, latitude: 47.62, longitude: -122.32, radius_meters: 250, is_active: true },
    ];

    render(<LocationMap sites={sites} center={[37.422, -122.084]} />);

    await waitFor(() => {
      expect(map.fitBounds).toHaveBeenCalledWith(
        [[47.6, -122.3], [47.62, -122.32]],
        { padding: [24, 24], maxZoom: 15 },
      );
    });
  });

  it("centers the map on a single authorized site", async () => {
    render(
      <LocationMap
        sites={[{ id: 1, latitude: 47.6, longitude: -122.3, radius_meters: 100, is_active: true }]}
        center={[37.422, -122.084]}
      />,
    );

    await waitFor(() => expect(map.setView).toHaveBeenCalledWith([47.6, -122.3], 15));
  });
});
