import { Component, type ReactNode } from "react";

export function StartupIssue({ title, detail, children }: { title: string; detail: string; children?: ReactNode }) {
  return <div role="alert" style={{ padding: 24, color: "#e4edf8", background: "#131d2b", font: "14px system-ui" }}>
    <strong>{title}</strong>
    <p>{children}</p>
    <textarea aria-label="Diagnostic details" readOnly value={detail} rows={4} style={{ width: "100%" }} />
    <button onClick={(event) => {
      const button = event.currentTarget;
      void navigator.clipboard?.writeText(detail).then(() => { button.textContent = "Copied"; }, () => {});
    }}>Copy details</button>
  </div>;
}

type Props = { children: ReactNode; scope: "app" | "preview" };
export class StartupBoundary extends Component<Props, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  render() {
    if (!this.state.error) return this.props.children;
    const preview = this.props.scope === "preview";
    return <StartupIssue title={preview ? "3D preview unavailable" : "Meshmelt could not open"}
      detail={`${this.state.error.message}\n${navigator.userAgent}\n${location.origin}`}>
      {preview ? "You can still convert your mesh and export STEP." : "Reload the page or reopen Meshmelt.exe."}
    </StartupIssue>;
  }
}
