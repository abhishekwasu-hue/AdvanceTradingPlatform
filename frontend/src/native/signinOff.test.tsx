import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { NATIVE_SIGNIN_OFF_EVENT } from "../api/client";
import { REASON_SENTENCES } from "../api/errors";
import { SigninOffNotice } from "./NativeFrame";
import frameSource from "./NativeFrame.tsx?raw";

describe("app sign-in switched off (ADR-0028 decision 3)", () => {
  it("says it in a plain sentence with the browser link", () => {
    const html = renderToStaticMarkup(<SigninOffNotice onClose={() => undefined} />);
    expect(html).toContain('data-native-notice="signin-off"');
    expect(html).toContain(REASON_SENTENCES.native_app_signin_disabled.replace(/:/g, ":"));
    expect(html).toContain("Open AiAlgoDesk in the browser");
    expect(html).toContain('rel="noopener noreferrer"');
  });
  it("is shown by the app frame when the client fires the event", () => {
    expect(NATIVE_SIGNIN_OFF_EVENT).toBe("atp:native-signin-off");
    expect(frameSource).toContain("addEventListener(NATIVE_SIGNIN_OFF_EVENT");
    expect(frameSource).toContain("{signinOff && <SigninOffNotice");
  });
});
