import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, type RouterHistory } from "@tanstack/react-router";
import { useState } from "react";

import { UploadProvider } from "../features/uploads/UploadProvider";
import { createAppRouter } from "./router";

interface AppProps {
  history?: RouterHistory;
}

/** Root component that wires data fetching and routing. */
export function App({ history }: AppProps) {
  const [queryClient] = useState(() => new QueryClient());
  const [router] = useState(() => createAppRouter(history));
  return (
    <QueryClientProvider client={queryClient}>
      <UploadProvider>
        <RouterProvider router={router} />
      </UploadProvider>
    </QueryClientProvider>
  );
}
