import { useQuery } from "@tanstack/react-query";
import { ApiError } from "../api/client";
import { apiUrl } from "../api/config";
import { getSession } from "../auth/session";
import { useObjectUrl } from "../useObjectUrl";

interface Props {
  path: string;
  alt: string;
  /** the listing was hidden by an admin, so only its owner can load the photo */
  hidden?: boolean;
  className?: string;
}

export function ListingPhoto({ path, alt, hidden, className }: Props) {
  if (hidden) return <PrivatePhoto path={path} alt={alt} className={className} />;
  return <img src={apiUrl(path)} alt={alt} className={className} />;
}

// an <img> cannot send the login, so fetch the photo and show the result
function PrivatePhoto({ path, alt, className }: Omit<Props, "hidden">) {
  const photo = useQuery({
    queryKey: ["photo", path],
    queryFn: async () => {
      const token = getSession()?.token;
      const response = await fetch(apiUrl(path), {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!response.ok) throw new ApiError(response.status, "Could not load the photo.");
      return response.blob();
    },
  });
  const url = useObjectUrl(photo.data);
  return <img src={url} alt={alt} className={className} />;
}
