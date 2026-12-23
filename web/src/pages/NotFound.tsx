import { Link } from "react-router";
import { Notice } from "../components/States";

export function NotFound() {
  return (
    <Notice title="Page not found">
      <Link to="/search" className="btn btn-primary">
        Go to search
      </Link>
    </Notice>
  );
}
