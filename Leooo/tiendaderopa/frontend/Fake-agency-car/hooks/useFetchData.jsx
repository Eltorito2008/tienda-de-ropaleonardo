import { useState, useEffect } from "react";
import { apiUrl } from "../config/api";

export default function useFetchData() {
  const [datos, setDatos] = useState([]);
  const [error, setError] = useState(null);
  const [cargando, setCargando] = useState(true);

  useEffect(() => {
    let cancelado = false;

    async function carga() {
      try {
        const respuesta = await fetch(apiUrl("/productos/"));
        const res = await respuesta.json();
        if (!respuesta.ok) {
          throw new Error(
            typeof res.detail === "string"
              ? res.detail
              : `El servidor respondió con estado ${respuesta.status}`,
          );
        }
        if (!Array.isArray(res)) {
          throw new Error("La respuesta del catálogo no tiene el formato esperado.");
        }
        if (!cancelado) {
          setDatos(res);
        }
      } catch (errorCarga) {
        if (!cancelado) {
          setError(
            errorCarga instanceof Error
              ? errorCarga.message
              : "No se pudo cargar el catálogo.",
          );
        }
      } finally {
        if (!cancelado) {
          setCargando(false);
        }
      }
    }

    carga();

    return () => {
      cancelado = true;
    };
  }, []);

  return { datos, error, cargando };
}