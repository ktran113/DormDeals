/** The form for posting a listing and for editing one. Photos only when posting. */
import { useState } from "react";
import {
  MAX_DESCRIPTION,
  MAX_PHOTO_BYTES,
  MAX_PHOTOS,
  MAX_TITLE,
  PHOTO_TYPES,
} from "../api/config";
import { AREAS, CONDITIONS } from "../labels";
import { centsToDollars, parseDollars } from "../money";
import type { Schemas } from "../api/client";
import { useObjectUrl } from "../useObjectUrl";
import { ErrorMessage } from "./States";

export type ListingValues = Omit<Schemas["Body_create_listings_post"], "photos">;

interface Props {
  initial?: ListingValues;
  withPhotos: boolean;
  submitLabel: string;
  submitting: boolean;
  error: Error | null;
  onSubmit: (values: ListingValues, photos: File[]) => void;
}

export function ListingForm(props: Props) {
  const { initial, withPhotos } = props;
  const [photos, setPhotos] = useState<File[]>([]);
  const [problem, setProblem] = useState<Error | null>(null);

  function addPhotos(files: File[]) {
    const tooBig = files.find((file) => file.size > MAX_PHOTO_BYTES);
    if (tooBig) {
      setProblem(new Error(`${tooBig.name} is larger than 15 MB.`));
      return;
    }
    if (photos.length + files.length > MAX_PHOTOS) {
      setProblem(new Error(`A listing can have at most ${MAX_PHOTOS} photos.`));
      return;
    }
    setProblem(null);
    setPhotos([...photos, ...files]);
  }

  function submit(form: FormData) {
    const text = (name: string) => (form.get(name) as string).trim();
    const price = parseDollars(text("price"));
    const fail = (message: string) => setProblem(new Error(message));
    if (!text("title")) return fail("Give the listing a title.");
    if (price === null) return fail("Enter a price from 0 to 10000, such as 15 or 15.50.");
    if (withPhotos && photos.length === 0) return fail("Add at least one photo.");
    setProblem(null);
    props.onSubmit(
      {
        title: text("title"),
        description: text("description"),
        price_cents: price,
        condition: text("condition") as ListingValues["condition"],
        area: text("area") as ListingValues["area"],
      },
      photos,
    );
  }

  return (
    <form
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        submit(new FormData(event.currentTarget));
      }}
    >
      <div className="field">
        <label htmlFor="title">Title</label>
        <input id="title" name="title" maxLength={MAX_TITLE} defaultValue={initial?.title} required />
      </div>
      <div className="field">
        <label htmlFor="price">Price ($)</label>
        <input
          id="price"
          name="price"
          inputMode="decimal"
          defaultValue={initial && centsToDollars(initial.price_cents)}
          required
        />
      </div>
      <Choice name="condition" text="Condition" options={CONDITIONS} initial={initial?.condition} />
      <Choice name="area" text="Area" options={AREAS} initial={initial?.area} />
      <div className="field">
        <label htmlFor="description">Description (optional)</label>
        <textarea
          id="description"
          name="description"
          rows={4}
          maxLength={MAX_DESCRIPTION}
          defaultValue={initial?.description}
        />
      </div>
      {withPhotos && (
        <>
          <div className="field">
            <label htmlFor="photos">
              Photos (1 to {MAX_PHOTOS}, the first is the cover)
            </label>
            <input
              id="photos"
              type="file"
              accept={PHOTO_TYPES}
              multiple
              onChange={(event) => {
                addPhotos([...(event.target.files ?? [])]);
                event.target.value = "";
              }}
            />
          </div>
          <ul className="thumbs">
            {photos.map((photo, n) => (
              <Thumbnail
                key={`${n}-${photo.name}`}
                photo={photo}
                number={n + 1}
                remove={() => setPhotos(photos.filter((_, i) => i !== n))}
              />
            ))}
          </ul>
        </>
      )}
      {/* by the button, where someone who just pressed it is looking */}
      <ErrorMessage error={problem ?? props.error} />
      <button type="submit" className="btn btn-primary" disabled={props.submitting}>
        {props.submitting ? "Saving..." : props.submitLabel}
      </button>
    </form>
  );
}

function Choice({
  name,
  text,
  options,
  initial,
}: {
  name: string;
  text: string;
  options: Record<string, string>;
  initial?: string;
}) {
  return (
    <div className="field">
      <label htmlFor={name}>{text}</label>
      <select id={name} name={name} defaultValue={initial}>
        {Object.entries(options).map(([value, option]) => (
          <option key={value} value={value}>
            {option}
          </option>
        ))}
      </select>
    </div>
  );
}

function Thumbnail({ photo, number, remove }: { photo: File; number: number; remove: () => void }) {
  const url = useObjectUrl(photo);
  return (
    <li>
      <img src={url} alt={`Preview of photo ${number}: ${photo.name}`} />
      <button type="button" className="btn btn-ghost btn-sm" onClick={remove}>
        Remove <span className="visually-hidden">photo {number}</span>
      </button>
    </li>
  );
}
