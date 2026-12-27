import { useEffect, useRef, useState } from "react";

type Recognizer = {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: (event: { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void;
  onerror: (event: { error: string }) => void;
  onend: () => void;
  start(): void;
  stop(): void;
  abort(): void;
};

type SpeechWindow = Window & {
  SpeechRecognition?: new () => Recognizer;
  webkitSpeechRecognition?: new () => Recognizer;
};

export function useGenieVoice(
  open: boolean,
  setPrompt: (text: string) => void,
  onTranscript?: (text: string) => void,
) {
  const active = useRef<Recognizer | null>(null);
  const keepListening = useRef(false);
  const finalTranscript = useRef("");
  const visibleTranscript = useRef("");
  const speaking = useRef<SpeechSynthesisUtterance | null>(null);
  const [listening, setListening] = useState(false);
  const [transcript, setTranscript] = useState("");
  const [readAloud, setReadAloud] = useState(false);
  const [notice, setNotice] = useState("");

  function silence() {
    if (speaking.current) {
      speaking.current = null;
      window.speechSynthesis.cancel();
    }
  }

  useEffect(() => {
    if (!open) return;
    return () => {
      const mic = active.current;
      active.current = null;
      keepListening.current = false;
      mic?.abort();
      silence();
      setListening(false);
      setTranscript("");
      setNotice("");
    };
  }, [open]);

  function stopAndSend() {
    keepListening.current = false;
    const mic = active.current;
    if (mic) {
      mic.stop();
      return;
    }
    setListening(false);
    const text = visibleTranscript.current.trim();
    if (text && onTranscript) onTranscript(text);
  }

  function dictate() {
    if (active.current || keepListening.current) {
      stopAndSend();
      return;
    }
    setNotice("");
    const browser = window as SpeechWindow;
    const Recognition = browser.SpeechRecognition ?? browser.webkitSpeechRecognition;
    if (!window.isSecureContext) {
      setNotice("Open Twiggy on localhost or HTTPS to use the microphone.");
      return;
    }
    if (!Recognition) {
      setNotice("This browser doesn’t support dictation. You can still type.");
      return;
    }
    silence();
    try {
      keepListening.current = true;
      finalTranscript.current = "";
      visibleTranscript.current = "";
      setTranscript("");

      const startRecognition = () => {
        if (!keepListening.current) return;
        const mic = new Recognition();
        // Each event contains the entire current session. Only carry over
        // finalized words from earlier sessions when the browser restarts.
        const prefix = finalTranscript.current;
        mic.lang = "en-IN";
        mic.continuous = true;
        mic.interimResults = true;
        active.current = mic;
        mic.onresult = event => {
          if (active.current !== mic) return;
          const finalized = [prefix], interim: string[] = [];
          for (const result of Array.from(event.results)) {
            const phrase = result[0]?.transcript.trim();
            if (phrase) (result.isFinal ? finalized : interim).push(phrase);
          }
          const text = [...finalized, ...interim].join(" ").trim();
          if (text.length > 300) {
            keepListening.current = false;
            active.current = null;
            setListening(false);
            setTranscript("");
            setPrompt("");
            setNotice("Please keep the request under 300 characters.");
            mic.stop();
            return;
          }
          finalTranscript.current = finalized.join(" ").trim();
          visibleTranscript.current = text;
          setTranscript(text);
          setPrompt(text);
        };
        mic.onerror = event => {
          if (active.current !== mic) return;
          if (event.error === "not-allowed" || event.error === "service-not-allowed") {
            keepListening.current = false;
            active.current = null;
            setListening(false);
            setTranscript("");
            setNotice("Allow microphone access in your browser or type below.");
          } else if (event.error !== "no-speech") {
            setNotice("Couldn’t hear that. Keep speaking or tap stop to send.");
          }
        };
        mic.onend = () => {
          if (active.current !== mic) return;
          active.current = null;
          if (keepListening.current) {
            window.setTimeout(startRecognition, 0);
            return;
          }
          setListening(false);
          const text = visibleTranscript.current.trim();
          if (!text) {
            setTranscript("");
            setNotice("I didn’t catch anything. Try again or type your request.");
          } else if (onTranscript) {
            setNotice("Sending your request…");
            onTranscript(text);
            setTranscript("");
          } else {
            setNotice("Check the words, then press send.");
          }
        };
        try {
          mic.start();
          setListening(true);
          setNotice("Listening… tap stop when you’re finished.");
        } catch {
          active.current = null;
          keepListening.current = false;
          setListening(false);
          setNotice("Couldn’t start your microphone. Try again or type your request.");
        }
      };
      startRecognition();
    } catch {
      active.current = null;
      keepListening.current = false;
      setListening(false);
      setNotice("Couldn’t start your microphone. Try again or type your request.");
    }
  }

  function speak(text: string) {
    if (!("speechSynthesis" in window)) {
      setNotice("Speech playback is unavailable in this browser.");
      return;
    }
    silence();
    const utterance = new SpeechSynthesisUtterance(text.replaceAll("₹", " rupees ").replaceAll("×", " times "));
    utterance.lang = "en-IN";
    utterance.onerror = () => {
      if (speaking.current === utterance) setNotice("Can’t read aloud. Check your browser’s speech settings.");
    };
    utterance.onend = () => {
      if (speaking.current === utterance) speaking.current = null;
    };
    speaking.current = utterance;
    window.speechSynthesis.speak(utterance);
  }

  function toggle() {
    if (!("speechSynthesis" in window)) return setNotice("Speech playback is unavailable in this browser.");
    silence();
    setReadAloud(!readAloud);
  }

  return { listening, dictate, readAloud, toggle, speak, silence, notice, setNotice, transcript };
}
