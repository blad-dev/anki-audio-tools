import "./styles.css";
import { initializeEditorRuntime } from "./runtime.js";

window.__aqeEditorInitialize = () => initializeEditorRuntime();
initializeEditorRuntime();
