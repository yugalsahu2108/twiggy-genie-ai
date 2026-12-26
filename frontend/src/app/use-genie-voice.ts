import { useEffect, useRef, useState } from "react";

type Recognizer = {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: (event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void;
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

export function useGenieVoice(open: boolean, setPrompt: (text: string) => void) {
  const active = useRef<Recognizer | null>(null);
  const speaking = useRef<SpeechSynthesisUtterance | null>(null);
  const [listening, setListening] = useState(false);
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
      mic?.abort();
      silence();
      setListening(false);
      setNotice("");
    };
  }, [open]);

  function dictate() {
    if (active.current) {
      active.current.stop();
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
      const mic = new Recognition();
      mic.lang = "en-IN";
      mic.continuous = false;
      mic.interimResults = false;
      active.current = mic;
      mic.onresult = event => {
        if (active.current !== mic) return;
        const text = event.results[0]?.[0]?.transcript.trim();
        if (!text || text.length > 300) setNotice("Please try a shorter request.");
        else {
          setPrompt(text);
          setNotice("Check the words, then press send.");
        }
      };
      mic.onerror = event => {
        if (active.current !== mic) return;
        setNotice(event.error === "not-allowed" ? "Allow microphone access in your browser or type below."
          : "Couldn’t hear that. Try again or type your request.");
      };
      mic.onend = () => {
        if (active.current === mic) {
          active.current = null;
          setListening(false);
        }
      };
      mic.start();
      setListening(true);
    } catch {
      active.current = null;
      setListening(false);
      setNotice("Couldn’t start your microphone. Try typing instead.");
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

  return { listening, dictate, readAloud, toggle, speak, silence, notice, setNotice };
}
