import { useBackToClose } from "./useBackToClose";
import { useIsMobile } from "./useIsMobile";
import { useMediaQuery } from "./useMediaQuery";

/**
 * Back closes an open menu or select list where fingers are used: on phones
 * and tablets. With a mouse a click beside it is as near, and Back leaves the
 * page as always.
 */
export function useMenuBackToClose(open: boolean, onClose: () => void) {
  const isMobile = useIsMobile();
  const touch = useMediaQuery("(hover: none) and (pointer: coarse)");
  useBackToClose(open && (isMobile || touch), onClose);
}
