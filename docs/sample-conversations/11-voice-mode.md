# Voice mode — manual sample

**Capabilities exercised:** voice, persona, rag, memory  
**Era:** `caltech-lectures`

---

Voice mode connects the browser microphone via an `AudioWorkletNode` to a backend WebSocket
(`/api/voice/ws`), which proxies to Gemini 2.5 Flash Native Audio Dialog. Function-calling for
`retrieve` and `recall_memory` is declared to the Live session so spoken answers stay grounded.

To capture a real voice transcript:

1. Start backend + frontend (see README).
2. Open <http://localhost:3000>, click the mic icon.
3. Speak a question (e.g. 'What is the principle of least action?').
4. The UI streams Feynman's spoken reply, with live captions and a citation drawer.
5. Click the mic again to end. Memory is extracted at session end.
