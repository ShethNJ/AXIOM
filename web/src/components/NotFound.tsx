import { Link } from "react-router-dom";
import { EmptyState } from "@/components/states";

export function NotFound() {
  return (
    <EmptyState title="Page not found" reason="This route does not exist in the control tower.">
      <Link to="/" className="text-sm text-accent underline-offset-4 hover:underline">
        Go to the Control Tower
      </Link>
    </EmptyState>
  );
}
