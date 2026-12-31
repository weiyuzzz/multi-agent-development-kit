import { useLayoutEffect, useRef } from "react";

export function useModalDialog() {
    const ref = useRef<HTMLDialogElement>(null);
    useLayoutEffect(() => {
        const dialog = ref.current;
        if (!dialog) return;
        dialog.showModal();
        // Close while still mounted so the browser can restore the exact opener.
        return () => dialog.close();
    }, []);
    return ref;
}
