import { Link } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";
import type { Permission } from "../../types";

/**
 * Page-level guard: renders `children` only for users who hold `permission`
 * (`"admin"`: administrators only).
 */
export default function RequirePermission({
  permission,
  children,
}: {
  permission: Permission | "admin";
  children: React.ReactNode;
}) {
  const { can, isAdmin, user } = useAuth();
  if (permission === "admin" ? isAdmin : can(permission))
    return <>{children}</>;
  return (
    <div className="mx-auto max-w-md py-16 text-center" data-horde="forbidden">
      <h1 className="mb-2 text-xl font-semibold text-gray-100">
        Not available for your account
      </h1>
      {/* Parental controls: nothing to ask for. */}
      {user?.allowed_channels == null && (
        <p className="mb-4 text-sm text-gray-400">
          {permission === "admin"
            ? "Only for administrators."
            : "Ask an administrator for access."}
        </p>
      )}
      <Link to="/" className="text-sm text-accent hover:underline">
        Back to the library
      </Link>
    </div>
  );
}
