/** Visual search. web/README.md walks through how this page works. */
import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link } from "react-router";
import { api, ApiError, unwrap, type Schemas } from "../api/client";
import { MAX_PHOTO_BYTES, PHOTO_TYPES } from "../api/config";
import { useHealth, useListingsStatus } from "../api/health";
import { ListingPhoto } from "../components/Photo";
import { SaveSearch } from "../components/SaveSearch";
import { ErrorMessage, useSlow } from "../components/States";
import { AREAS, CONDITIONS, label } from "../labels";
import { formatPrice } from "../money";
import { useObjectUrl } from "../useObjectUrl";

const SAMPLES = [
  { file: "chair.jpg", name: "office chair" },
  { file: "headphones.jpg", name: "headphones" },
  { file: "backpack.jpg", name: "backpack" },
];

async function search(photo: File): Promise<Schemas["GroupedResults"]> {
  if (photo.size > MAX_PHOTO_BYTES) throw new ApiError(413, "The file is larger than 15 MB.");
  const form = new FormData();
  form.append("file", photo);
  const results = await unwrap(
    api.POST("/search", {
      params: { query: { grouped: true } },
      // the types describe a file as a string; the form is what gets sent
      body: { file: photo.name },
      bodySerializer: () => form,
    }),
  );
  // a server from before listings ignores `grouped` and sends a bare list
  return Array.isArray(results) ? { listings: [], catalog: results } : results;
}

export function Search() {
  const [photo, setPhoto] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const preview = useObjectUrl(photo);
  const input = useRef<HTMLInputElement>(null);
  const resultsTop = useRef<HTMLElement>(null);
  const run = useMutation({ mutationFn: search });
  const slow = useSlow(run.isPending);
  const [sampleError, setSampleError] = useState<Error | null>(null);
  const health = useHealth().data;

  function choose(file: File | undefined) {
    // a new photo mid-search would sit next to the old photo's results
    if (!file || run.isPending) return;
    setPhoto(file);
    setSampleError(null);
    run.reset();
  }

  function start(file: File) {
    run.mutate(file);
    // on a phone the results are below the fold
    resultsTop.current?.scrollIntoView?.({ behavior: "smooth" });
  }

  async function trySample(file: string) {
    try {
      const response = await fetch(`/samples/${file}`);
      if (!response.ok) throw new Error(`sample photo: HTTP ${response.status}`);
      const sample = new File([await response.blob()], file, { type: "image/jpeg" });
      choose(sample);
      start(sample);
    } catch (error) {
      console.error(error);
      setSampleError(new Error("Could not load the sample photo. Try again, or upload your own."));
    }
  }

  return (
    <>
      <h1>Visual search</h1>
      <section className="panel card">
        <input
          ref={input}
          type="file"
          accept={PHOTO_TYPES}
          hidden
          aria-label="Photo to search with"
          onChange={(event) => {
            choose(event.target.files?.[0]);
            event.target.value = "";
          }}
        />
        <div
          className={dragging ? "upload-zone drag-over" : "upload-zone"}
          onDragOver={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragging(false);
            const file = event.dataTransfer.files[0];
            if (file?.type.startsWith("image/")) choose(file);
          }}
        >
          {preview ? (
            <img src={preview} alt="The photo you chose" className="preview" />
          ) : (
            <p>Drop a photo of a dorm item here, or choose one.</p>
          )}
          <div className="actions">
            {photo && (
              <button
                type="button"
                className="btn btn-primary"
                disabled={run.isPending}
                onClick={() => start(photo)}
              >
                {run.isPending ? "Searching..." : "Find similar items"}
              </button>
            )}
            <button
              type="button"
              className={photo ? "btn btn-ghost" : "btn btn-primary"}
              disabled={run.isPending}
              onClick={() => input.current?.click()}
            >
              {photo ? "Choose another photo" : "Choose photo"}
            </button>
          </div>
        </div>
        <div className="sample-row">
          <span>No photo handy? Try one:</span>
          {SAMPLES.map((sample) => (
            <button
              key={sample.file}
              type="button"
              className="sample-btn"
              disabled={run.isPending}
              onClick={() => void trySample(sample.file)}
            >
              <img src={`/samples/${sample.file}`} alt={`Search with a sample ${sample.name} photo`} />
            </button>
          ))}
        </div>
        {/* keyed, so that another photo gets an empty form */}
        {health?.alerts && photo && (
          <SaveSearch
            key={`${photo.name} ${photo.size} ${photo.lastModified}`}
            photo={photo}
            live={health.alerts_live === true}
          />
        )}
      </section>

      <section ref={resultsTop} aria-label="Search results">
        <p className="state" role="status">
          {run.isPending &&
            (slow
              ? "Waking the server. The first search after a quiet spell takes longer."
              : "Searching...")}
          {run.isSuccess &&
            `Found ${run.data.listings.length + run.data.catalog.length} similar items.`}
        </p>
        <ErrorMessage
          error={run.error ?? sampleError}
          retry={run.error && photo ? () => start(photo) : undefined}
        />
        {run.data && <Results results={run.data} />}
      </section>
    </>
  );
}

function Results({ results }: { results: Schemas["GroupedResults"] }) {
  const listingsOn = useListingsStatus() === "on";
  return (
    <>
      {(listingsOn || results.listings.length > 0) && (
        <section aria-labelledby="for-sale">
          <h2 id="for-sale">For sale by students</h2>
          {results.listings.length === 0 ? (
            <p className="state">No similar student listings.</p>
          ) : (
            <ul className="results-grid">
              {results.listings.map((item) => (
                <li key={item.id} className="result-card card">
                  <Link to={`/listings/${item.id}`}>
                    <ListingPhoto path={item.photo} alt={item.title} />
                    <div className="result-info">
                      <h3>{item.title}</h3>
                      <div className="result-price">{formatPrice(item.price_cents)}</div>
                      <div className="result-source">
                        {label(CONDITIONS, item.condition)} · {label(AREAS, item.area)}
                      </div>
                      <span className="matched-pill">{percent(item.score)} match</span>
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
      <section aria-labelledby="catalog">
        <h2 id="catalog">Similar products in the catalog</h2>
        <p className="hint">From an Amazon reference catalog, not items for sale nearby.</p>
        {results.catalog.length === 0 ? (
          <p className="state">No similar items found. Try a different photo.</p>
        ) : (
          <ul className="results-grid">
            {results.catalog.map((item) => (
              <li key={item.id} className="result-card card">
                {item.image_url && (
                  <img
                    src={item.image_url}
                    alt={item.title}
                    onError={(event) => (event.currentTarget.style.visibility = "hidden")}
                  />
                )}
                <div className="result-info">
                  <h3>{item.title}</h3>
                  <div className="result-price">
                    {item.price ? `$${item.price.toFixed(2)}` : "Price unlisted"}
                  </div>
                  <div className="result-source">{item.category?.replace(/_/g, " ")}</div>
                  <span className="matched-pill">{percent(item.score)} match</span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

const percent = (score: number) => `${(score * 100).toFixed(1)}%`;
