import { useEffect } from "react";
import { Circle, MapContainer, Marker, TileLayer, useMap } from "react-leaflet";
import L from "leaflet";
import "leaflet/dist/leaflet.css";

const pin = L.divIcon({
  className: "facetrack-map-marker",
  html: "<span></span>",
  iconSize: [24, 24],
  iconAnchor: [12, 22],
});

function FitSites({ sites }) {
  const map = useMap();

  useEffect(() => {
    if (!sites.length) return;
    const positions = sites.map((site) => [site.latitude, site.longitude]);
    if (positions.length === 1) {
      map.setView(positions[0], 15);
    } else {
      map.fitBounds(positions, { padding: [24, 24], maxZoom: 15 });
    }
  }, [map, sites]);

  return null;
}

export default function LocationMap({ sites, center }) {
  return (
    <MapContainer center={center} zoom={sites.length ? 15 : 3} scrollWheelZoom={false}>
      <FitSites sites={sites} />
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      {sites.map((site) => {
        const color = site.is_active ? "var(--ft-forest)" : "var(--ft-burgundy)";
        return <span key={site.id}>
          <Marker position={[site.latitude, site.longitude]} icon={pin} alt={site.name} title={site.name} />
          <Circle
            center={[site.latitude, site.longitude]}
            radius={site.radius_meters}
            pathOptions={{ color, fillColor: color, fillOpacity: site.is_active ? 0.12 : 0.05 }}
          />
        </span>;
      })}
    </MapContainer>
  );
}
