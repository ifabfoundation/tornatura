import React, { Fragment } from "react";
import { useParams } from "react-router-dom";
import { useAppDispatch, useAppSelector } from "../../../hooks";
import { headerbarActions } from "../../headerbar/state/headerbar-slice";
import { fieldsSelectors } from "../state/fields-slice";
import { AgriField, Point } from "@tornatura/coreapis";
import * as turf from "@turf/turf";
import { BollettinoResponse, fetchCultureReport } from "../../../services/model-api";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Container, Row, Col } from "react-bootstrap";
import { getFieldMapGeoJson } from "../../companies/pages/company-fields";

function getFieldCentroid(field?: AgriField): { lat: number; lng: number } | null {
  if (!field?.map?.length) {
    return null;
  }
  const points: Point[] = field.map;
  if (points.length < 3) {
    return { lat: points[0].lat, lng: points[0].lng };
  }
  const coords = points.map((p) => [p.lng, p.lat]);
  const polygon = turf.polygon([coords]);
  const centroid = turf.centroid(polygon);
  return {
    lng: centroid.geometry.coordinates[0],
    lat: centroid.geometry.coordinates[1],
  };
}

// I bollettini escono ogni settimana; in stagione la pausa piu' lunga osservata nel 2026 tra due
// bollettini della stessa zona e' stata di 4 settimane (Bologna e Ferrara, agosto). Oltre 3
// settimane senza un report nuovo l'utente pensa a un guasto: diciamo che e' l'ultimo pubblicato.
const GIORNI_REPORT_FERMO = 21;

// In Emilia-Romagna i bollettini si fermano a fine stagione (2026: ultimi tra il 16 settembre e il
// 2 ottobre) e riprendono a febbraio (2026: dal 3 febbraio). La frase sulla stagione si mostra solo
// in questi mesi, perche' un report fermo d'estate puo' voler dire solo che la coltura non c'era
// negli ultimi bollettini.
const MESI_PAUSA_ER = [9, 10, 11, 0]; // ottobre, novembre, dicembre, gennaio (getMonth)

function giorniDalReport(reportDate?: string): number | null {
  if (!reportDate) {
    return null;
  }
  const data = new Date(reportDate);
  if (Number.isNaN(data.getTime())) {
    return null;
  }
  return Math.floor((Date.now() - data.getTime()) / 86_400_000);
}

function formatDataEstesa(reportDate: string) {
  return new Date(reportDate).toLocaleDateString("it-IT", {
    day: "numeric",
    month: "long",
    year: "numeric",
  });
}

/**
 * Etichetta AI, link alla fonte ed esito dei controlli, sopra il testo del report.
 * Il report lo scrive un modello linguistico: chi lo legge deve saperlo, poterlo confrontare
 * col bollettino ufficiale e sapere se i controlli lo hanno verificato (revisione JIPM, 12/2026).
 */
const ESITI: Record<string, { classe: string; testo: string }> = {
  verificato: {
    classe: "alert-success",
    testo: "Verificato: il report è stato confrontato con il bollettino e non sono emerse differenze.",
  },
  con_avvisi: {
    classe: "alert-warning",
    testo:
      "Verificato con avvisi: alcuni elementi non corrispondono esattamente al bollettino. Per le decisioni controlla il bollettino ufficiale.",
  },
  non_verificato: {
    classe: "alert-danger",
    testo:
      "Questo report non è stato verificato. Consulta il bollettino ufficiale prima di prendere decisioni.",
  },
};

function AvvisoReport({ report }: { report: BollettinoResponse | null }) {
  if (!report?.content) {
    return null;
  }
  const esito = report.verification?.stato ? ESITI[report.verification.stato] : undefined;
  return (
    <Fragment>
      <div className="d-flex flex-wrap align-items-center gap-2 mb-3 font-s-label">
        <span className="badge text-bg-secondary">Generato con intelligenza artificiale</span>
        <span>Riassunto del bollettino fitosanitario regionale, scritto da un modello linguistico.</span>
        {report.source_url && (
          <a href={report.source_url} target="_blank" rel="noopener noreferrer">
            Apri il bollettino ufficiale
          </a>
        )}
      </div>
      {esito && <div className={`alert ${esito.classe} py-2`}>{esito.testo}</div>}
    </Fragment>
  );
}

function formatHarvestName(harvest?: string) {
  if (!harvest) {
    return "Coltura";
  }

  return harvest
    .split("_")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

export function FieldModelBollettini() {
  const dispatch = useAppDispatch();
  const { fieldId } = useParams();
  const currentField = useAppSelector((state) =>
    fieldsSelectors.selectFieldbyId(state, fieldId ?? "default"),
  );
  const [report, setReport] = React.useState<BollettinoResponse | null>(null);
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  const centroid = React.useMemo(() => getFieldCentroid(currentField), [currentField]);

  React.useEffect(() => {
    dispatch(
      headerbarActions.setTitle({
        title: `Bollettino: ${formatHarvestName(currentField?.harvest)}`,
        subtitle: "Bollettini fitosanitari",
      }),
    );
  }, [currentField?.harvest, dispatch]);

  React.useEffect(() => {
    if (!currentField?.harvest) {
      setReport(null);
      setError("La coltura del campo non è disponibile.");
      setLoading(false);
      return;
    }

    if (!centroid) {
      setReport(null);
      setError("Posizione del campo non disponibile.");
      setLoading(false);
      return;
    }

    const lat = Number(centroid.lat.toFixed(6));
    const lng = Number(centroid.lng.toFixed(6));

    setLoading(true);
    setError(null);
    fetchCultureReport(currentField.harvest, lat, lng)
      .then((data) => {
        setReport(data);
      })
      .catch((err) => {
        setReport(null);
        setError(
          err instanceof Error
            ? err.message
            : "Non è stato possibile caricare il bollettino del campo.",
        );
      })
      .finally(() => {
        setLoading(false);
      });
  }, [centroid, currentField?.harvest]);

  const title = `Bollettino fitosanitario: ${formatHarvestName(currentField?.harvest)}`;

  const geoJson = getFieldMapGeoJson(currentField);
  geoJson.properties = {
    fill: "%23FFFFFF",
    "fill-opacity": 0.4,
    stroke: "%23FFFFFF",
    "stroke-width": 3,
    "stroke-opacity": 1,
  };

  const processDate = (dateStr?: string) => {
    if (!dateStr) return "-";
    // const input = "2025-10-01";
    // const input = "2026-01-26T07:24:30.177695";
    const date = new Date(dateStr);
    if (date) {
      return date.toLocaleDateString("en-GB", {
        day: "2-digit",
        month: "2-digit",
        year: "2-digit",
      });
    }
    return dateStr ?? "-";
  };
  const processProvince = (provinceStr?: string) => {
    if (provinceStr === "bologna_ferrara") {
      return "Bologna e Ferrara";
    }
   
    if (!provinceStr) {
      return "-";
    }

    const specialCases: Record<string, string> = {
      forli_cesena: "Forlì-Cesena",
      reggio_emilia: "Reggio Emilia",
    };
  
    if (specialCases[provinceStr]) {
      return specialCases[provinceStr];
    }
  
    return provinceStr
      .split("_")
      .map(word => word.charAt(0).toUpperCase() + word.slice(1))
      .join(" ");
  };

  return (
    <Container fluid className="mb-5">
      <Row>
        <Col>
          {error && <div className="alert alert-danger">{error}</div>}
          {loading && <div>Caricamento report...</div>}
          {!loading && !error && (
            <Fragment>
              {report?.report_date &&
                (giorniDalReport(report.report_date) ?? 0) > GIORNI_REPORT_FERMO && (
                  <div className="alert alert-warning font-s">
                    <strong>Nessun aggiornamento dal {formatDataEstesa(report.report_date)}.</strong>{" "}
                    È l'ultimo bollettino pubblicato dalla Regione per questa coltura in questa
                    zona.{" "}
                    {report.region === "emilia_romagna" &&
                      MESI_PAUSA_ER.includes(new Date().getMonth()) &&
                      "In Emilia-Romagna i bollettini si fermano in autunno, a fine stagione, e riprendono a febbraio. "}
                    Quando ne uscirà uno nuovo comparirà qui da solo.
                  </div>
                )}
              <section className="soft bg-white">
                <Row>
                  <Col md={6} xl={4} xxl={3}>
                    <div className="position-relative me-md-4 mb-2 mb-md-0">
                      <img
                        src={`https://api.mapbox.com/styles/v1/mapbox/satellite-streets-v12/static/geojson(${JSON.stringify(
                          geoJson,
                        )})/auto/1024x1024?padding=160&access_token=${process.env.REACT_APP_MAPBOX_API_TOKEN}`}
                        alt="Field Map"
                        className="img-fluid rounded ratio-1-1 d-block"
                      />
                      {/* <button
                        className="trnt_btn slim-y narrow-x secondary type-rounded position-absolute top-0 end-0 m-3 bg-white"
                        onClick={() => navigate(`/m/companies/${companyId}/fields/${fieldId}/map`)}
                      >
                        <Icon iconName={"fullscreen"} color={"black"} />
                      </button> */}
                    </div>
                  </Col>
                  <Col>
                    <Row>
                      <Col xl={12} className="mb-5">
                        <h1 className="">{title}</h1>
                      </Col>

                      <Col className="col-6 col-lg-4 col-xl-3 iiinfo-col mt-2 mb-2">
                        <div className="iiinfo-label font-s-label">Provincia</div>
                        <div className="iiinfo-value font-l-600">
                          {processProvince(report?.province)}
                        </div>
                      </Col>

                      <Col className="col-6 col-lg-4 col-xl-3 iiinfo-col mt-2 mb-2">
                        <div className="iiinfo-label font-s-label">Data del report</div>
                        <div className="iiinfo-value font-l-600">
                          {processDate(report?.report_date)}
                        </div>
                      </Col>

                      <Col className="col-6 col-lg-4 col-xl-3 iiinfo-col mt-2 mb-2">
                        <div className="iiinfo-label font-s-label">Aggiornato il</div>
                        <div className="iiinfo-value font-l-600">
                          {processDate(report?.last_modified)}
                        </div>
                      </Col>

                      <Col className="col-6 col-lg-4 col-xl-3 iiinfo-col mt-2 mb-2 opacity-05">
                        <div className="iiinfo-label font-s-label">File</div>
                        <div className="iiinfo-value font-s-600">{report?.filename ?? "-"}</div>
                      </Col>
                    </Row>
                  </Col>
                </Row>
              </section>

              <section className="soft bg-white">
                <AvvisoReport report={report} />
                <div id="model-markdown">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>
                    {report?.content ?? "Nessun contenuto disponibile per questo bollettino."}
                  </ReactMarkdown>
                </div>
              </section>
            </Fragment>
          )}
        </Col>
      </Row>
    </Container>
  );
}
