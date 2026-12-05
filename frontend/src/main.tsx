import React, { Suspense, lazy, useEffect } from "react";
import ReactDOM from "react-dom/client";
import {
  createBrowserRouter,
  RouterProvider,
  Routes,
  Route,
  useLocation,
} from "react-router-dom";
import { QueryClientProvider } from "@tanstack/react-query";
import * as TooltipPrimitive from "@radix-ui/react-tooltip";
import { MotionConfig } from "motion/react";
import { queryClient } from "./lib/api";
import { useUI, resolvedTheme } from "./lib/store";
import { PublicLayout, WorkspaceLayout } from "./components/Layout";
import { DraftNavigation } from "./components/DraftNavigation";
import { CommandPalette } from "./components/CommandPalette";
import { Loading, Toasts, Button } from "./components/ui";
import "./styles.css";
const publicPages = () => import("./pages/Public");
const Home = lazy(() => publicPages().then((m) => ({ default: m.HomePage }))),
  PublicList = lazy(() =>
    publicPages().then((m) => ({ default: m.PublicList })),
  ),
  Detail = lazy(() => publicPages().then((m) => ({ default: m.PublicDetail }))),
  About = lazy(() => publicPages().then((m) => ({ default: m.AboutPage }))),
  PublicPlans = lazy(() =>
    publicPages().then((m) => ({ default: m.PublicPlans })),
  ),
  PublicAnalytics = lazy(() =>
    publicPages().then((m) => ({ default: m.PublicAnalytics })),
  ),
  NotFound = lazy(() => publicPages().then((m) => ({ default: m.NotFound })));
const Auth = lazy(() => import("./pages/Auth")),
  Dashboard = lazy(() => import("./pages/Dashboard")),
  Content = lazy(() => import("./pages/Content")),
  Editor = lazy(() =>
    import("./pages/Content").then((m) => ({ default: m.ContentEditor })),
  ),
  Practice = lazy(() =>
    import("./pages/Practice").then((m) => ({ default: m.PracticePage })),
  ),
  Reviews = lazy(() =>
    import("./pages/Practice").then((m) => ({ default: m.ReviewsPage })),
  ),
  Research = lazy(() => import("./pages/Archive")),
  ImportPage = lazy(() => import("./pages/Import")),
  Plans = lazy(() =>
    import("./pages/Planning").then((m) => ({ default: m.PlansPage })),
  ),
  Tasks = lazy(() =>
    import("./pages/Planning").then((m) => ({ default: m.TasksPage })),
  ),
  Calendar = lazy(() =>
    import("./pages/Planning").then((m) => ({ default: m.CalendarPage })),
  ),
  Study = lazy(() =>
    import("./pages/Analytics").then((m) => ({ default: m.StudyPage })),
  ),
  Analytics = lazy(() =>
    import("./pages/Analytics").then((m) => ({ default: m.AnalyticsPage })),
  ),
  ModelStudio = lazy(() =>
    import("./components/AIStudio").then((m) => ({ default: m.AIStudio })),
  ),
  Settings = lazy(() =>
    import("./pages/Admin").then((m) => ({ default: m.SettingsPage })),
  ),
  Categories = lazy(() =>
    import("./pages/Admin").then((m) => ({ default: m.CategoriesPage })),
  ),
  Files = lazy(() =>
    import("./pages/Admin").then((m) => ({ default: m.FilesPage })),
  );
class ErrorBoundary extends React.Component<
  { children: React.ReactNode },
  { error: boolean }
> {
  state = { error: false };
  static getDerivedStateFromError() {
    return { error: true };
  }
  render() {
    if (this.state.error)
      return (
        <div className="empty-state">
          <h2>页面遇到了一点问题</h2>
          <p>请刷新重试，已保存的内容不会丢失。</p>
          <Button onClick={() => window.location.reload()}>刷新页面</Button>
        </div>
      );
    return this.props.children;
  }
}
function ScrollReset() {
  const { pathname } = useLocation();
  useEffect(() => {
    window.scrollTo({ top: 0, behavior: "instant" });
  }, [pathname]);
  return null;
}
function App() {
  const theme = useUI((s) => s.theme),
    motion = useUI((s) => s.motion);
  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const update = () =>
      (document.documentElement.dataset.theme = resolvedTheme(theme));
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, [theme]);
  return (
    <MotionConfig
      reducedMotion={motion === "low" ? "always" : "user"}
      transition={{ duration: motion === "enhanced" ? 0.3 : 0.2 }}
    >
      <TooltipPrimitive.Provider>
        <>
          <DraftNavigation />
          <ScrollReset />
          <ErrorBoundary>
            <Suspense fallback={<Loading />}>
              <Routes>
                <Route element={<PublicLayout />}>
                  <Route index element={<Home />} />
                  <Route
                    path="categories"
                    element={<ArticleIndex by="分类" />}
                  />
                  <Route path="tags" element={<ArticleIndex by="标签" />} />
                  <Route path="archive" element={<ArticleIndex by="归档" />} />
                  <Route path="about" element={<About />} />
                  <Route path="content/:id" element={<Detail />} />
                  <Route path="plans" element={<PublicPlans />} />
                  <Route path="analytics" element={<PublicAnalytics />} />
                  {(
                    [
                      ["projects", "project"],
                      ["blog", "article"],
                      ["notes", "note"],
                      ["knowledge", "question"],
                      ["algorithms", "algorithm"],
                      ["interviews", "interview"],
                      ["pages", "page"],
                    ] as const
                  ).map(([path, kind]) => (
                    <React.Fragment key={path}>
                      <Route path={path} element={<PublicList kind={kind} />} />
                      <Route path={`${path}/:id`} element={<Detail />} />
                    </React.Fragment>
                  ))}
                  <Route path="*" element={<NotFound />} />
                </Route>
                <Route path="login" element={<Auth />} />
                <Route path="workspace" element={<WorkspaceLayout />}>
                  <Route index element={<Dashboard />} />
                  <Route path="questions/:id" element={<Question />} />
                  <Route path="dossiers" element={<ProjectDossier />} />
                  <Route path="notebooks" element={<Notebooks />} />
                  <Route path="saved-notes" element={<Notebooks saved />} />
                  <Route path="content/:kind" element={<Content />} />
                  <Route path="new/:kind" element={<Editor />} />
                  <Route path="editor/:id" element={<Editor />} />
                  <Route
                    path="favorites"
                    element={
                      <Content forcedKind="question" filter="favorite" />
                    }
                  />
                  <Route
                    path="wrong"
                    element={<Content forcedKind="question" filter="wrong" />}
                  />
                  <Route path="practice" element={<Practice />} />
                  <Route path="reviews" element={<Reviews />} />
                  <Route path="research" element={<Research />} />
                  <Route path="import" element={<ImportPage />} />
                  <Route path="import/:id" element={<ImportPage />} />
                  <Route path="plans" element={<Plans />} />
                  <Route path="tasks" element={<Tasks />} />
                  <Route path="calendar" element={<Calendar />} />
                  <Route path="study" element={<Study />} />
                  <Route path="analytics" element={<Analytics />} />
                  <Route path="models" element={<ModelStudio />} />
                  <Route path="settings" element={<Settings />} />
                  <Route path="categories" element={<Categories />} />
                  <Route path="tags" element={<Categories />} />
                  <Route path="files" element={<Files />} />
                </Route>
              </Routes>
            </Suspense>
          </ErrorBoundary>
          <CommandPalette />
          <Toasts />
        </>
      </TooltipPrimitive.Provider>
    </MotionConfig>
  );
}
const ArticleIndex = lazy(() => import("./pages/ArticleIndex"));
const ProjectDossier = lazy(() =>
  import("./components/ProjectDossier").then((m) => ({
    default: m.ProjectDossier,
  })),
);
const Question = lazy(() => import("./pages/Question"));
const Notebooks = lazy(() => import("./pages/Notebooks"));
const router = createBrowserRouter([{ path: "*", element: <App /> }]);
ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </React.StrictMode>,
);
