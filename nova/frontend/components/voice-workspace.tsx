"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ConnectionState, createAudioAnalyser, isAudioTrack, Room, RoomEvent, Track } from "livekit-client";

import { HologramOrb, resolveOrbVisualState } from "@/components/hologram-orb";
import { useAuth } from "@/hooks/use-auth";
import { getVoiceToken } from "@/lib/api";
import type { CompanionPresence, DesktopAction } from "@/types/desktop";

type VoiceStatus = "connecting" | "connected" | "disconnected";
type AgentLifecycleState = "listening" | "thinking" | "speaking";

interface AudioAnalyserHandle {
  calculateVolume: () => number;
  cleanup: () => Promise<void>;
}

const EVENT_TOPIC = "nova.voice.events";
const ACK_TOPIC = "nova.voice.ack";

interface ActiveAgentInfo {
  name: string;
  displayName: string;
  reason?: string;
}

const AGENT_BADGE_STYLES: Record<string, { bg: string; text: string; border: string; icon: string }> = {
  main_assistant: {
    bg: "bg-cyan-500/10",
    text: "text-cyan-300",
    border: "border-cyan-400/30",
    icon: "🤖",
  },
  research: {
    bg: "bg-emerald-500/10",
    text: "text-emerald-300",
    border: "border-emerald-400/30",
    icon: "🔬",
  },
  coding: {
    bg: "bg-violet-500/10",
    text: "text-violet-300",
    border: "border-violet-400/30",
    icon: "💻",
  },
  productivity: {
    bg: "bg-amber-500/10",
    text: "text-amber-300",
    border: "border-amber-400/30",
    icon: "⚡",
  },
  rag: {
    bg: "bg-sky-500/10",
    text: "text-sky-300",
    border: "border-sky-400/30",
    icon: "K",
  },
};

interface ToolCallInfo {
  toolName: string;
  status: "running" | "completed" | "confirmation_required" | "failed";
  arguments?: Record<string, unknown>;
  success?: boolean;
  requiresConfirmation?: boolean;
  resultSummary?: string;
  error?: string;
}

export function VoiceWorkspace() {
  const { user, accessToken, isLoading: isAuthLoading } = useAuth();
  const [status, setStatus] = useState<VoiceStatus>("disconnected");
  const [agentState, setAgentState] = useState<AgentLifecycleState>("listening");
  const [activeAgent, setActiveAgent] = useState<ActiveAgentInfo>({
    name: "main_assistant",
    displayName: "Main Assistant",
  });
  const [userTranscript, setUserTranscript] = useState<string | null>(null);
  const [agentTranscript, setAgentTranscript] = useState<string | null>(null);
  const [activeToolCall, setActiveToolCall] = useState<ToolCallInfo | null>(null);
  const [memoryNotification, setMemoryNotification] = useState<{
    type: string;
    content?: string;
    count?: number;
  } | null>(null);
  const [toolConfirmation, setToolConfirmation] = useState<{
    toolName: string;
    prompt: string;
    arguments?: Record<string, unknown>;
  } | null>(null);
  const [confirmationResult, setConfirmationResult] = useState<{
    toolName: string;
    outcome: "confirmed" | "declined" | "timed_out";
  } | null>(null);

  // JARVIS Mode Companion & Desktop Action States
  const [companionPresence, setCompanionPresence] = useState<CompanionPresence>({
    online: false,
    lastSeen: null,
  });
  const [desktopActions, setDesktopActions] = useState<DesktopAction[]>([]);
  const [wakeWordNotice, setWakeWordNotice] = useState<{
    wakeWord: string;
    transcript: string;
  } | null>(null);

  const [isMicEnabled, setIsMicEnabled] = useState(false);
  const [isUserSpeaking, setIsUserSpeaking] = useState(false);
  const [isAgentSpeaking, setIsAgentSpeaking] = useState(false);
  const [canPlayAudio, setCanPlayAudio] = useState(true);
  const [lastAcknowledgement, setLastAcknowledgement] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [typedInput, setTypedInput] = useState("");
  const [isSendingTyped, setIsSendingTyped] = useState(false);

  const sendTypedText = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed || !roomRef.current || status !== "connected") {
        return;
      }
      try {
        setIsSendingTyped(true);
        setUserTranscript(trimmed);
        const payload = JSON.stringify({ type: "user_chat", text: trimmed });
        const encoded = new TextEncoder().encode(payload);
        await roomRef.current.localParticipant.publishData(encoded as any, {
          reliable: true,
          topic: EVENT_TOPIC,
        });
        setTypedInput("");
      } catch (err) {
        console.error("Failed to send typed message:", err);
      } finally {
        setIsSendingTyped(false);
      }
    },
    [status],
  );

  const roomRef = useRef<Room | null>(null);
  const connectRoomRef = useRef<() => Promise<void>>(async () => undefined);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const acknowledgementTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const memoryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const reconnectAttemptRef = useRef(0);
  const isConnectingRef = useRef(false);
  const intentionalDisconnectRef = useRef(false);
  const audioContainerRef = useRef<HTMLDivElement>(null);
  const agentAnalyserRef = useRef<AudioAnalyserHandle | null>(null);
  const micAnalyserRef = useRef<AudioAnalyserHandle | null>(null);
  const agentStateRef = useRef<AgentLifecycleState>(agentState);
  const isAgentSpeakingRef = useRef(isAgentSpeaking);
  const isMicEnabledRef = useRef(isMicEnabled);

  agentStateRef.current = agentState;
  isAgentSpeakingRef.current = isAgentSpeaking;
  isMicEnabledRef.current = isMicEnabled;

  const cleanupAgentAnalyser = useCallback(() => {
    const handle = agentAnalyserRef.current;
    agentAnalyserRef.current = null;
    if (handle) {
      void handle.cleanup().catch(() => undefined);
    }
  }, []);

  const cleanupMicAnalyser = useCallback(() => {
    const handle = micAnalyserRef.current;
    micAnalyserRef.current = null;
    if (handle) {
      void handle.cleanup().catch(() => undefined);
    }
  }, []);

  const getLiveAudioLevel = useCallback((): number => {
    const room = roomRef.current;
    if (agentStateRef.current === "speaking" || isAgentSpeakingRef.current) {
      const analyserVol = agentAnalyserRef.current?.calculateVolume() ?? 0;
      let participantVol = 0;
      if (room) {
        for (const participant of Array.from(room.remoteParticipants.values())) {
          if (participant.isAgent && participant.audioLevel > participantVol) {
            participantVol = participant.audioLevel;
          }
        }
      }
      return Math.max(analyserVol, participantVol);
    }
    if (isMicEnabledRef.current) {
      const micVol = micAnalyserRef.current?.calculateVolume() ?? 0;
      const localVol = room?.localParticipant.audioLevel ?? 0;
      return Math.max(micVol, localVol);
    }
    return 0;
  }, []);

  const clearReconnectTimer = useCallback(() => {
    if (reconnectTimerRef.current !== null) {
      clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
  }, []);

  const clearAudioElements = useCallback(() => {
    audioContainerRef.current?.querySelectorAll("audio").forEach((element) => element.remove());
  }, []);

  const scheduleReconnect = useCallback(() => {
    if (intentionalDisconnectRef.current || reconnectTimerRef.current !== null) {
      return;
    }
    const delay = Math.min(1000 * 2 ** reconnectAttemptRef.current, 8000);
    reconnectAttemptRef.current += 1;
    reconnectTimerRef.current = setTimeout(() => {
      reconnectTimerRef.current = null;
      void connectRoomRef.current();
    }, delay);
  }, []);

  const connectRoom = useCallback(async () => {
    if (!accessToken || isConnectingRef.current || roomRef.current?.state === ConnectionState.Connected) {
      return;
    }

    isConnectingRef.current = true;
    setStatus("connecting");
    setError(null);
    setIsUserSpeaking(false);
    setIsAgentSpeaking(false);

    const room = new Room({
      adaptiveStream: true,
      dynacast: true,
      disconnectOnPageLeave: true,
    });
    roomRef.current = room;

    room.on(RoomEvent.Reconnecting, () => {
      setStatus("connecting");
      setIsUserSpeaking(false);
      setIsAgentSpeaking(false);
    });
    room.on(RoomEvent.Reconnected, () => {
      reconnectAttemptRef.current = 0;
      setStatus("connected");
      setError(null);
    });
    room.on(RoomEvent.Disconnected, () => {
      if (roomRef.current === room) {
        roomRef.current = null;
      }
      setStatus("disconnected");
      setIsMicEnabled(false);
      setIsUserSpeaking(false);
      setIsAgentSpeaking(false);
      setAgentState("listening");
      clearAudioElements();
      cleanupAgentAnalyser();
      cleanupMicAnalyser();
      if (!intentionalDisconnectRef.current) {
        scheduleReconnect();
      }
    });
    room.on(RoomEvent.ActiveSpeakersChanged, (speakers) => {
      const localIdentity = room.localParticipant.identity;
      setIsUserSpeaking(speakers.some((participant) => participant.identity === localIdentity));
      setIsAgentSpeaking(speakers.some((participant) => participant.isAgent));
    });
    const updateCompanionPresence = (participant: any, isLeaving = false) => {
      const isCompanion =
        participant.identity?.startsWith("companion:") ||
        participant.attributes?.role === "desktop-companion";
      if (!isCompanion) return;

      if (isLeaving) {
        setCompanionPresence((prev) => ({
          ...prev,
          online: false,
          lastSeen: new Date(),
        }));
      } else {
        setCompanionPresence({
          online: true,
          version: participant.attributes?.version || "0.1.0",
          os: participant.attributes?.os || "Windows",
          lastSeen: new Date(),
        });
      }
    };

    room.on(RoomEvent.ParticipantConnected, (participant) => {
      updateCompanionPresence(participant, false);
    });

    room.on(RoomEvent.ParticipantDisconnected, (participant) => {
      updateCompanionPresence(participant, true);
    });

    room.on(RoomEvent.ParticipantAttributesChanged, (attributes, participant) => {
      const isCompanion =
        participant.identity?.startsWith("companion:") ||
        attributes.role === "desktop-companion";
      if (isCompanion) {
        setCompanionPresence((prev) => ({
          online: true,
          version: attributes.version || prev.version || "0.1.0",
          os: attributes.os || prev.os || "Windows",
          lastSeen: new Date(),
        }));
      }

      if (participant.isAgent) {
        const stateAttr = attributes["lk.agent.state"] as AgentLifecycleState | undefined;
        if (stateAttr) {
          setAgentState(stateAttr);
          setIsAgentSpeaking(stateAttr === "speaking");
        }
        const agentName = attributes["nova.agent.name"];
        const agentDisplay = attributes["nova.agent.display_name"];
        if (agentName && agentDisplay) {
          setActiveAgent({ name: agentName, displayName: agentDisplay });
        }
      }
    });
    room.on(RoomEvent.TrackSubscribed, (track, _publication, participant) => {
      if (track.kind !== Track.Kind.Audio || !participant.isAgent) {
        return;
      }
      const audioElement = track.attach();
      audioElement.autoplay = true;
      audioElement.setAttribute("aria-label", "NOVA voice response");
      audioContainerRef.current?.appendChild(audioElement);
      if (isAudioTrack(track)) {
        cleanupAgentAnalyser();
        try {
          agentAnalyserRef.current = createAudioAnalyser(track, {
            fftSize: 128,
            smoothingTimeConstant: 0.72,
          });
        } catch {
          // AudioContext may require a user gesture; participant.audioLevel fallback still drives pulse
        }
      }
    });
    room.on(RoomEvent.TrackUnsubscribed, (track, _publication, participant) => {
      track.detach().forEach((element) => element.remove());
      if (participant?.isAgent && track.kind === Track.Kind.Audio) {
        cleanupAgentAnalyser();
      }
    });
    room.on(RoomEvent.DataReceived, (payload, participant, _kind, topic) => {
      if (!participant?.isAgent) {
        return;
      }

      if (topic === EVENT_TOPIC) {
        try {
          const raw = new TextDecoder().decode(payload);
          const data = JSON.parse(raw);

          if (data.type === "agent_state") {
            setAgentState(data.state);
            setIsAgentSpeaking(data.state === "speaking");
            if (data.agent_display_name) {
              setActiveAgent({
                name: data.agent_name || "main_assistant",
                displayName: data.agent_display_name,
              });
            }
          } else if (data.type === "active_agent") {
            setActiveAgent({
              name: data.name,
              displayName: data.display_name,
              reason: data.reason,
            });
          } else if (data.type === "user_transcript") {
            setUserTranscript(data.text);
          } else if (data.type === "agent_transcript") {
            setAgentTranscript(data.text);
            if (data.agent_display_name) {
              setActiveAgent({
                name: data.agent_name || "main_assistant",
                displayName: data.agent_display_name,
              });
            }
          } else if (data.type === "tool_call") {
            let summary = "";
            if (data.status === "running") {
              if (data.tool_name === "web_search") summary = `🔎 Searching web for "${data.arguments?.query || ''}"...`;
              else if (data.tool_name === "file_search") summary = `📁 Searching files matching "${data.arguments?.pattern || ''}"...`;
              else if (data.tool_name === "document_reader") summary = `📄 Reading document "${data.arguments?.path || ''}"...`;
              else if (data.tool_name === "create_report") summary = `📝 Creating report "${data.arguments?.title || ''}"...`;
              else if (data.tool_name === "RAG_search" || data.tool_name === "rag_search") summary = "🔎 Searching knowledge...";
              else summary = `⚙️ Executing tool "${data.tool_name}"...`;
            } else if (data.status === "completed") {
              if (data.tool_name === "web_search") {
                const count = Array.isArray(data.data?.results) ? data.data.results.length : 0;
                summary = `✓ ${count} sources found`;
              } else if (data.tool_name === "file_search") {
                const count = Array.isArray(data.data?.matches) ? data.data.matches.length : 0;
                summary = `✓ ${count} files found`;
              } else if (data.tool_name === "document_reader") {
                summary = `✓ Document read successfully (${data.data?.characters || 0} characters)`;
              } else if (data.tool_name === "create_report") {
                summary = `✓ Report saved to ${data.data?.file_path || 'reports'}`;
              } else if (data.tool_name === "RAG_search" || data.tool_name === "rag_search") {
                const count = Number(data.data?.source_count ?? (Array.isArray(data.data?.sources) ? data.data.sources.length : 0));
                summary = `✓ ${count} sources found`;
              } else {
                summary = `✓ Tool executed successfully`;
              }
            } else if (data.status === "confirmation_required") {
              summary = `⚠️ Explicit confirmation required before executing this action`;
            } else if (data.status === "failed") {
              summary = `❌ Execution failed: ${data.error || "Unknown error"}`;
            }

            setActiveToolCall({
              toolName: data.tool_name,
              status: data.status,
              arguments: data.arguments,
              success: data.success,
              requiresConfirmation: data.requires_confirmation,
              resultSummary: summary,
              error: data.error,
            });
          } else if (data.type === "memory_proposal") {
            if (memoryTimerRef.current !== null) {
              clearTimeout(memoryTimerRef.current);
              memoryTimerRef.current = null;
            }
            setMemoryNotification({ type: "proposal", content: data.content });
          } else if (data.type === "memory_saved") {
            if (memoryTimerRef.current !== null) {
              clearTimeout(memoryTimerRef.current);
            }
            setMemoryNotification({ type: "saved", content: data.content });
            memoryTimerRef.current = setTimeout(() => {
              setMemoryNotification(null);
              memoryTimerRef.current = null;
            }, 3000);
          } else if (data.type === "memory_recalled") {
            if (memoryTimerRef.current !== null) {
              clearTimeout(memoryTimerRef.current);
            }
            setMemoryNotification({ type: "recalled", count: data.count });
            memoryTimerRef.current = setTimeout(() => {
              setMemoryNotification(null);
              memoryTimerRef.current = null;
            }, 3000);
          } else if (data.type === "tool_confirmation_request") {
            setToolConfirmation({
              toolName: data.tool_name,
              prompt: data.prompt || `Action '${data.tool_name}' requires your approval.`,
              arguments: data.arguments,
            });
          } else if (data.type === "tool_confirmation_result") {
            setToolConfirmation(null);
            setConfirmationResult({
              toolName: data.tool_name,
              outcome: data.outcome,
            });
            setTimeout(() => setConfirmationResult(null), 4000);
          } else if (data.type === "desktop_action") {
            setDesktopActions((prev) => {
              const existingIdx = prev.findIndex((a) => a.id === data.id);
              const updated: DesktopAction = {
                id: data.id,
                tool_name: data.action || "desktop_action",
                action: data.action,
                target: data.target,
                input_params: { url: data.url, target: data.target },
                success: data.state === "opened",
                status: data.state,
                error: data.error,
                execution_time_ms: data.execution_time_ms,
                created_at: new Date().toISOString(),
              };
              if (existingIdx >= 0) {
                const next = [...prev];
                next[existingIdx] = updated;
                return next;
              }
              return [updated, ...prev.slice(0, 9)];
            });
          } else if (data.type === "wake_word_ignored") {
            setWakeWordNotice({
              wakeWord: data.wake_word,
              transcript: data.transcript,
            });
            setTimeout(() => setWakeWordNotice(null), 4000);
          } else if (data.type === "session_terminated") {
            intentionalDisconnectRef.current = true;
            clearReconnectTimer();
            const message =
              data.reason === "idle_timeout"
                ? `Voice session disconnected after ${data.limit_seconds ?? 300}s of inactivity.`
                : `Voice session ended (${data.reason || "session limit reached"}).`;
            setError(message);
            void room.disconnect();
          } else if (data.type === "error") {
            setError(data.message || "An error occurred during voice processing.");
          }
        } catch {
          // Ignore invalid JSON payloads
        }
      } else if (topic === ACK_TOPIC) {
        const message = new TextDecoder().decode(payload);
        setLastAcknowledgement(message);
        if (acknowledgementTimerRef.current !== null) {
          clearTimeout(acknowledgementTimerRef.current);
        }
        acknowledgementTimerRef.current = setTimeout(() => setLastAcknowledgement(null), 5000);
      }
    });
    room.on(RoomEvent.AudioPlaybackStatusChanged, () => {
      setCanPlayAudio(room.canPlaybackAudio);
    });
    room.on(RoomEvent.TrackSubscriptionFailed, (_trackSid, participant) => {
      setError(`Could not subscribe to audio from ${participant.identity}.`);
    });

    try {
      const voiceSession = await getVoiceToken(accessToken);
      await room.connect(voiceSession.server_url, voiceSession.participant_token);

      // Check existing participants for companion presence
      for (const p of Array.from(room.remoteParticipants.values())) {
        const isComp =
          p.identity?.startsWith("companion:") ||
          p.attributes?.role === "desktop-companion";
        if (isComp) {
          setCompanionPresence({
            online: true,
            version: p.attributes?.version || "0.1.0",
            os: p.attributes?.os || "Windows",
            lastSeen: new Date(),
          });
          break;
        }
      }
      await room.localParticipant.setMicrophoneEnabled(true);
      setIsMicEnabled(room.localParticipant.isMicrophoneEnabled);
      setCanPlayAudio(room.canPlaybackAudio);
      setStatus("connected");
      reconnectAttemptRef.current = 0;
    } catch (caughtError) {
      setStatus("disconnected");
      setError(caughtError instanceof Error ? caughtError.message : "Unable to connect to the voice room.");
      intentionalDisconnectRef.current = true;
      await room.disconnect().catch(() => undefined);
      intentionalDisconnectRef.current = false;
      if (roomRef.current === room) {
        roomRef.current = null;
      }
    } finally {
      isConnectingRef.current = false;
    }
  }, [accessToken, cleanupAgentAnalyser, cleanupMicAnalyser, clearAudioElements, scheduleReconnect]);

  connectRoomRef.current = connectRoom;

  useEffect(() => {
    if (status !== "connected" || !isMicEnabled) {
      cleanupMicAnalyser();
      return;
    }
    const micTrack = roomRef.current?.localParticipant.getTrackPublication(Track.Source.Microphone)?.track;
    if (micTrack && isAudioTrack(micTrack) && !micAnalyserRef.current) {
      try {
        micAnalyserRef.current = createAudioAnalyser(micTrack, {
          cloneTrack: false,
          fftSize: 128,
          smoothingTimeConstant: 0.72,
        });
      } catch {
        // Fallback to localParticipant.audioLevel when Web Audio API is constrained
      }
    }
  }, [status, isMicEnabled, cleanupMicAnalyser]);

  useEffect(() => {
    if (!accessToken) {
      return;
    }
    intentionalDisconnectRef.current = false;
    void connectRoom();

    return () => {
      intentionalDisconnectRef.current = true;
      clearReconnectTimer();
      if (acknowledgementTimerRef.current !== null) {
        clearTimeout(acknowledgementTimerRef.current);
      }
      if (memoryTimerRef.current !== null) {
        clearTimeout(memoryTimerRef.current);
      }
      cleanupAgentAnalyser();
      cleanupMicAnalyser();
      const room = roomRef.current;
      roomRef.current = null;
      clearAudioElements();
      if (room) {
        void room.disconnect();
      }
    };
  }, [accessToken, cleanupAgentAnalyser, cleanupMicAnalyser, clearAudioElements, clearReconnectTimer, connectRoom]);

  async function toggleMicrophone() {
    const room = roomRef.current;
    if (!room || status !== "connected") {
      return;
    }
    try {
      await room.localParticipant.setMicrophoneEnabled(!isMicEnabled);
      setIsMicEnabled(room.localParticipant.isMicrophoneEnabled);
    } catch (caughtError) {
      setError(caughtError instanceof Error ? caughtError.message : "Unable to change microphone state.");
    }
  }

  async function toggleConnection() {
    const room = roomRef.current;
    if (status === "connected" || status === "connecting") {
      intentionalDisconnectRef.current = true;
      clearReconnectTimer();
      cleanupAgentAnalyser();
      cleanupMicAnalyser();
      if (room) {
        await room.disconnect();
      }
      roomRef.current = null;
      setStatus("disconnected");
      setIsMicEnabled(false);
      intentionalDisconnectRef.current = false;
      return;
    }
    intentionalDisconnectRef.current = false;
    await connectRoom();
  }

  async function enableAudio() {
    const room = roomRef.current;
    if (!room) {
      return;
    }
    try {
      await room.startAudio();
      setCanPlayAudio(room.canPlaybackAudio);
    } catch {
      setError("The browser blocked audio playback. Try clicking again.");
    }
  }

  if (isAuthLoading) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#02060c] text-sm text-cyan-200/70">
        Checking your session...
      </main>
    );
  }

  if (!user || !accessToken) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#02060c] bg-[radial-gradient(ellipse_at_center,rgba(8,145,178,0.16),transparent_60%)] px-6 py-12 text-slate-100">
        <div className="rounded-3xl border border-cyan-500/20 bg-slate-950/85 p-8 text-center shadow-[0_0_60px_rgba(6,182,212,0.12)] backdrop-blur">
          <p className="text-sm text-slate-300">Sign in to open the Voice Workspace.</p>
          <Link
            href="/login"
            className="mt-5 inline-flex rounded-xl bg-cyan-500 px-5 py-3 text-sm font-semibold text-slate-950 transition hover:bg-cyan-400"
          >
            Sign in
          </Link>
        </div>
      </main>
    );
  }

  const statusLabel = status === "connected" ? "Connected" : status === "connecting" ? "Connecting" : "Disconnected";
  const statusColor = status === "connected" ? "bg-emerald-400" : status === "connecting" ? "bg-amber-400" : "bg-slate-500";

  const lifecycleLabel =
    agentState === "thinking"
      ? "Thinking & Routing..."
      : agentState === "speaking"
      ? "Speaking"
      : "Listening";

  const lifecycleColor =
    agentState === "thinking"
      ? "bg-amber-400 animate-pulse"
      : agentState === "speaking"
      ? "bg-cyan-400 animate-pulse"
      : "bg-emerald-400";

  const orbState = resolveOrbVisualState({
    voiceStatus: status,
    agentState,
    isMicEnabled,
    isUserSpeaking,
    isAgentSpeaking,
    hasError: error !== null,
  });

  const orbCaption =
    orbState === "error"
      ? "Attention Needed"
      : orbState === "offline"
      ? "Core Offline"
      : orbState === "connecting"
      ? "Establishing Link..."
      : orbState === "speaking"
      ? `${activeAgent.displayName} Speaking`
      : orbState === "processing"
      ? "Thinking & Routing..."
      : orbState === "listening"
      ? isUserSpeaking
        ? "Voice Detected"
        : "Listening"
      : "Standby — Mic Muted";

  const badgeStyle = AGENT_BADGE_STYLES[activeAgent.name] || AGENT_BADGE_STYLES.main_assistant;

  return (
    <main className="min-h-screen bg-[#02060c] bg-[radial-gradient(ellipse_at_50%_18%,rgba(8,145,178,0.16),transparent_58%)] px-4 py-6 text-slate-100 sm:px-6 sm:py-8">
      <div className="mx-auto max-w-5xl">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <Link href="/" className="flex items-center gap-3">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl border border-cyan-400/40 bg-cyan-500/15 font-bold text-cyan-200 shadow-[0_0_20px_rgba(34,211,238,0.2)]">
              N
            </span>
            <span className="font-semibold tracking-tight text-white">NOVA</span>
          </Link>
          <div className="flex flex-wrap items-center gap-2.5 sm:gap-3">
            {/* Companion Presence Badge (Task 1) */}
            <div
              className={`flex items-center gap-2 rounded-full border px-3 py-1.5 text-xs font-semibold transition-all ${
                companionPresence.online
                  ? "border-emerald-400/30 bg-emerald-500/10 text-emerald-300 shadow-sm"
                  : "border-slate-700/80 bg-slate-900/70 text-slate-400"
              }`}
              title={
                companionPresence.online
                  ? `NOVA Desktop Companion v${companionPresence.version || "0.1.0"} (${companionPresence.os || "Windows"}) is connected via LiveKit RPC.`
                  : companionPresence.lastSeen
                  ? `Companion offline. Last seen ${new Date(companionPresence.lastSeen).toLocaleTimeString()}.`
                  : "Desktop companion is offline. Start the companion on your PC to enable desktop actions."
              }
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  companionPresence.online ? "bg-emerald-400 animate-pulse" : "bg-slate-500"
                }`}
              />
              <span>{companionPresence.online ? "Companion Online" : "Companion Offline"}</span>
              {companionPresence.online && companionPresence.os && (
                <span className="text-[10px] font-normal text-emerald-300/80">({companionPresence.os})</span>
              )}
            </div>

            {/* Active Agent Badge */}
            <div className={`flex items-center gap-2 rounded-full border px-3.5 py-1.5 text-xs font-semibold ${badgeStyle.border} ${badgeStyle.bg} ${badgeStyle.text}`}>
              <span>{badgeStyle.icon}</span>
              <span>{activeAgent.displayName}</span>
            </div>
            <Link href="/knowledge" className="text-sm font-semibold text-slate-400 transition hover:text-cyan-300">
              Knowledge
            </Link>
            <Link href="/memory" className="text-sm font-semibold text-slate-400 transition hover:text-cyan-300">
              Memory
            </Link>
            <Link href="/" className="text-sm font-semibold text-slate-400 transition hover:text-cyan-300">
              Exit workspace
            </Link>
          </div>
        </header>

        <section className="mt-8 grid gap-6 lg:grid-cols-[1.15fr_0.85fr] lg:items-center">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.26em] text-cyan-400">Multi-Agent Voice Pipeline</p>
            <h1 className="mt-3 text-3xl font-semibold tracking-tight text-white sm:text-5xl">Voice Workspace</h1>
            <p className="mt-3 max-w-xl text-sm leading-6 text-slate-300 sm:text-base sm:leading-7">
              Speak naturally into your microphone. NOVA routes your requests to specialized agents (Main Assistant, Research, Coding, and Productivity) with live speech recognition, real-time reasoning, and synthesized voice responses.
            </p>
          </div>

          <div className="rounded-3xl border border-cyan-500/20 bg-slate-950/75 p-5 shadow-[0_0_50px_rgba(6,182,212,0.08)] backdrop-blur sm:p-6">
            <div className="flex items-center justify-between">
              <span className="text-sm font-semibold text-slate-400">Room connection</span>
              <span className="flex items-center gap-2 text-sm font-semibold text-white">
                <span className={`h-2.5 w-2.5 rounded-full ${statusColor}`} />
                {statusLabel}
              </span>
            </div>

            {/* Lifecycle Status & Active Agent */}
            <div className="mt-4 flex items-center justify-between rounded-2xl border border-slate-800/90 bg-slate-900/70 p-3">
              <span className="text-xs font-semibold uppercase tracking-[0.16em] text-slate-400">Agent Status</span>
              <span className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                <span className={`h-2.5 w-2.5 rounded-full ${lifecycleColor}`} />
                {lifecycleLabel}
              </span>
            </div>

            <div className="mt-4 grid grid-cols-2 gap-3">
              <ActivityIndicator active={isUserSpeaking} label="You" stateText={isUserSpeaking ? "Speaking" : "Quiet"} />
              <ActivityIndicator
                active={isAgentSpeaking || agentState === "speaking"}
                label={activeAgent.displayName}
                stateText={agentState === "thinking" ? "Thinking" : agentState === "speaking" ? "Speaking" : "Ready"}
              />
            </div>

            <button
              onClick={() => void toggleConnection()}
              className="mt-4 w-full rounded-xl border border-slate-700/80 bg-slate-900/80 px-4 py-2.5 text-sm font-semibold text-slate-200 transition hover:border-cyan-400/50 hover:text-white"
            >
              {status === "connected" || status === "connecting" ? "Disconnect" : "Reconnect"}
            </button>
          </div>
        </section>

        {/* Centered Holographic Orb Stage & Live Controls */}
        <section className="mt-6 rounded-3xl border border-cyan-500/20 bg-[#02060c] p-4 shadow-[0_0_80px_rgba(6,182,212,0.12)] sm:p-8">
          <div className="flex flex-col items-center text-center">
            <div className="relative flex w-full flex-col items-center justify-center overflow-hidden rounded-2xl bg-[#02060c]">
              <HologramOrb
                voiceStatus={status}
                agentState={agentState}
                isMicEnabled={isMicEnabled}
                isUserSpeaking={isUserSpeaking}
                isAgentSpeaking={isAgentSpeaking}
                hasError={error !== null}
                getAudioLevel={getLiveAudioLevel}
                className="h-[300px] w-full max-w-3xl sm:h-[380px] lg:h-[420px]"
              />
              <p className="pointer-events-none relative -mt-7 mb-2 rounded-full border border-cyan-500/20 bg-slate-950/70 px-3.5 py-1 text-[11px] font-semibold uppercase tracking-[0.22em] text-cyan-200/85 backdrop-blur">
                {orbCaption}
              </p>
            </div>

            <div className="mt-5 flex flex-wrap items-center justify-center gap-3">
              <button
                onClick={() => void toggleMicrophone()}
                disabled={status !== "connected"}
                className="rounded-xl border border-cyan-400/40 bg-cyan-500/15 px-5 py-2.5 text-sm font-semibold text-cyan-100 shadow-[0_0_24px_rgba(34,211,238,0.18)] transition hover:border-cyan-300/70 hover:bg-cyan-500/25 disabled:cursor-not-allowed disabled:opacity-45"
              >
                {isMicEnabled ? "Mute microphone" : "Unmute microphone"}
              </button>
              {!canPlayAudio && status === "connected" && (
                <button
                  onClick={() => void enableAudio()}
                  className="rounded-xl border border-cyan-500/30 bg-slate-900/80 px-4 py-2.5 text-sm font-semibold text-cyan-300 transition hover:border-cyan-400/60 hover:text-cyan-200"
                >
                  Click to enable audio
                </button>
              )}
            </div>

            {error && (
              <p className="mt-4 max-w-xl rounded-xl border border-amber-400/30 bg-amber-950/40 px-4 py-2.5 text-sm text-amber-200 backdrop-blur">
                {error}
              </p>
            )}

            {/* Tool Execution Status Card */}
            {activeToolCall && (
              <div
                className={`mt-6 w-full max-w-xl rounded-2xl border p-4 text-left transition-all duration-300 ${
                  activeToolCall.status === "running"
                    ? "border-amber-400/30 bg-amber-950/35 text-amber-100"
                    : activeToolCall.status === "confirmation_required"
                    ? "border-orange-400/35 bg-orange-950/40 text-orange-100"
                    : activeToolCall.status === "completed"
                    ? "border-emerald-400/30 bg-emerald-950/35 text-emerald-100"
                    : "border-rose-400/30 bg-rose-950/35 text-rose-100"
                }`}
              >
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="text-base">
                      {activeToolCall.status === "running"
                        ? "⚙️"
                        : activeToolCall.status === "confirmation_required"
                        ? "⚠️"
                        : activeToolCall.status === "completed"
                        ? "✓"
                        : "❌"}
                    </span>
                    <span className="text-xs font-bold uppercase tracking-wider">
                      Tool: {activeToolCall.toolName}
                    </span>
                  </div>
                  <span className="text-xs font-semibold uppercase tracking-wider">
                    {activeToolCall.status === "running"
                      ? "Executing..."
                      : activeToolCall.status === "confirmation_required"
                      ? "Confirmation Required"
                      : activeToolCall.status === "completed"
                      ? "Success"
                      : "Failed"}
                  </span>
                </div>
                <p className="mt-2 text-sm font-medium">
                  {activeToolCall.resultSummary || "Tool action in progress..."}
                </p>
              </div>
            )}

            {/* Memory Notification Card */}
            {memoryNotification && (
              <div
                className={`mt-4 w-full max-w-xl rounded-2xl border p-4 text-left transition-all duration-300 ${
                  memoryNotification.type === "proposal"
                    ? "border-amber-400/30 bg-amber-950/35 text-amber-100"
                    : memoryNotification.type === "saved"
                    ? "border-emerald-400/30 bg-emerald-950/35 text-emerald-100"
                    : "border-cyan-400/30 bg-cyan-950/35 text-cyan-100"
                }`}
              >
                <div className="flex items-center gap-2">
                  <span className="text-base">
                    {memoryNotification.type === "proposal"
                      ? "💾"
                      : memoryNotification.type === "saved"
                      ? "✓"
                      : "🧠"}
                  </span>
                  <span className="text-sm font-medium">
                    {memoryNotification.type === "proposal" &&
                      `Should I remember: '${memoryNotification.content}'?`}
                    {memoryNotification.type === "saved" &&
                      `Memory saved: '${memoryNotification.content}'`}
                    {memoryNotification.type === "recalled" &&
                      `Recalled ${memoryNotification.count} memories`}
                  </span>
                </div>
              </div>
            )}

            {/* Tool Confirmation Dialog (HITL — Part 8) */}
            {toolConfirmation && (
              <div className="mt-4 w-full max-w-xl rounded-2xl border-2 border-amber-400/50 bg-amber-950/55 p-5 text-left shadow-lg backdrop-blur transition-all duration-300">
                <div className="flex items-start gap-3">
                  <span className="mt-0.5 text-2xl">⚠️</span>
                  <div className="flex-1">
                    <h4 className="text-sm font-bold text-amber-200">Action Requires Approval</h4>
                    <p className="mt-1 text-sm text-amber-100">
                      <span className="font-mono font-semibold">{toolConfirmation.toolName}</span>
                      {" wants to execute."}
                    </p>
                    <p className="mt-2 text-xs text-amber-200/80">{toolConfirmation.prompt}</p>
                    <p className="mt-3 text-xs italic text-amber-300/80">
                      Say &quot;yes&quot; or &quot;no&quot; to respond by voice, or use the buttons below.
                    </p>
                    <div className="mt-3 flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => void sendTypedText("yes")}
                        className="rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm transition hover:bg-emerald-500"
                      >
                        ✓ Approve
                      </button>
                      <button
                        type="button"
                        onClick={() => void sendTypedText("no")}
                        className="rounded-lg bg-red-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm transition hover:bg-red-500"
                      >
                        ✕ Deny
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* Tool Confirmation Result Notification */}
            {confirmationResult && (
              <div
                className={`mt-4 w-full max-w-xl rounded-2xl border p-4 text-left transition-all duration-300 ${
                  confirmationResult.outcome === "confirmed"
                    ? "border-emerald-400/30 bg-emerald-950/35 text-emerald-100"
                    : confirmationResult.outcome === "declined"
                    ? "border-rose-400/30 bg-rose-950/35 text-rose-100"
                    : "border-slate-700 bg-slate-900/70 text-slate-300"
                }`}
              >
                <div className="flex items-center gap-2">
                  <span className="text-base">
                    {confirmationResult.outcome === "confirmed"
                      ? "✅"
                      : confirmationResult.outcome === "declined"
                      ? "🚫"
                      : "⏰"}
                  </span>
                  <span className="text-sm font-medium">
                    {confirmationResult.outcome === "confirmed" &&
                      `Action '${confirmationResult.toolName}' approved and executing.`}
                    {confirmationResult.outcome === "declined" &&
                      `Action '${confirmationResult.toolName}' was denied.`}
                    {confirmationResult.outcome === "timed_out" &&
                      `Action '${confirmationResult.toolName}' timed out and was auto-declined.`}
                  </span>
                </div>
              </div>
            )}

            {/* Wake Word Ignored Hint (Task 5) */}
            {wakeWordNotice && (
              <div className="mt-4 flex w-full max-w-xl items-start justify-between rounded-2xl border border-amber-400/35 bg-amber-950/40 p-4 text-left shadow-sm transition-all duration-300">
                <div>
                  <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-amber-300">
                    <span>👂</span>
                    <span>Wake Word Required</span>
                  </div>
                  <p className="mt-1 text-xs text-amber-100">
                    Spoken turn ignored because it did not start with &quot;{wakeWordNotice.wakeWord}&quot;.
                  </p>
                  <p className="mt-1 text-[11px] italic text-amber-200/80">
                    Say &quot;{wakeWordNotice.wakeWord} {wakeWordNotice.transcript}&quot; or adjust wake-word in Settings.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setWakeWordNotice(null)}
                  className="rounded-lg p-1 text-xs font-semibold text-amber-200 hover:bg-amber-900/50"
                >
                  ✕
                </button>
              </div>
            )}

            {/* Desktop Action Cards (Task 2 & 3) */}
            {desktopActions.length > 0 && (
              <div className="mt-5 w-full max-w-xl space-y-3">
                {desktopActions.slice(0, 3).map((action) => {
                  const isOffline = action.status === "companion_offline";
                  const isAwaiting = action.status === "awaiting_confirmation";
                  const isOpened = action.status === "opened";
                  const isDenied = action.status === "denied";
                  const isFailed = action.status === "failed";

                  return (
                    <div
                      key={action.id}
                      className={`rounded-2xl border p-4 text-left shadow-sm transition-all duration-300 ${
                        isOpened
                          ? "border-emerald-400/30 bg-emerald-950/35 text-emerald-100"
                          : isAwaiting
                          ? "border-amber-400/40 bg-amber-950/45 text-amber-100 ring-2 ring-amber-400/20"
                          : isOffline
                          ? "border-orange-400/30 bg-orange-950/35 text-orange-100"
                          : isDenied || isFailed
                          ? "border-rose-400/30 bg-rose-950/35 text-rose-100"
                          : "border-cyan-400/30 bg-cyan-950/35 text-cyan-100"
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2">
                          <span className="text-base">
                            {isOpened
                              ? "💻"
                              : isAwaiting
                              ? "⚠️"
                              : isOffline
                              ? "🔌"
                              : isDenied
                              ? "🚫"
                              : isFailed
                              ? "❌"
                              : "⏳"}
                          </span>
                          <span className="text-xs font-bold uppercase tracking-wider text-slate-300">
                            JARVIS Action
                          </span>
                        </div>
                        <span
                          className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-bold uppercase tracking-wider ${
                            isOpened
                              ? "bg-emerald-500/20 text-emerald-300"
                              : isAwaiting
                              ? "bg-amber-500/20 text-amber-300 animate-pulse"
                              : isOffline
                              ? "bg-orange-500/20 text-orange-300"
                              : isDenied
                              ? "bg-rose-500/20 text-rose-300"
                              : isFailed
                              ? "bg-red-500/20 text-red-300"
                              : "bg-cyan-500/20 text-cyan-300"
                          }`}
                        >
                          {action.status.replace("_", " ")}
                        </span>
                      </div>

                      <p className="mt-2 text-sm font-semibold text-white">
                        {action.label || `${action.action}: ${action.target}`}
                      </p>

                      {action.error && (
                        <p className="mt-1 text-xs text-rose-300">{action.error}</p>
                      )}

                      {/* Offline Browser Fallback Card (Task 3) */}
                      {isOffline && (
                        <div className="mt-3 rounded-xl border border-orange-400/25 bg-slate-950/70 p-3 text-xs">
                          {action.input_params?.url ? (
                            <div>
                              <p className="mb-2 text-slate-300">
                                Desktop companion is offline. You can open the allow-listed site directly in your browser:
                              </p>
                              <a
                                href={String(action.input_params.url)}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-cyan-500 focus:outline-none focus:ring-2 focus:ring-cyan-400"
                              >
                                <span>Open {action.target || "Site"}</span>
                                <span>↗</span>
                              </a>
                            </div>
                          ) : (
                            <div>
                              <p className="text-slate-300">
                                Local companion required to launch desktop applications ({action.target}).
                              </p>
                              <Link
                                href="/settings#desktop-companion"
                                className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-cyan-300 hover:text-cyan-200"
                              >
                                View Companion Setup Instructions →
                              </Link>
                            </div>
                          )}
                        </div>
                      )}

                      {/* Awaiting Approval Controls */}
                      {isAwaiting && (
                        <div className="mt-3 flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => void sendTypedText("yes")}
                            className="rounded-lg bg-emerald-600 px-3 py-1 text-xs font-semibold text-white hover:bg-emerald-500"
                          >
                            ✓ Approve
                          </button>
                          <button
                            type="button"
                            onClick={() => void sendTypedText("no")}
                            className="rounded-lg bg-rose-600 px-3 py-1 text-xs font-semibold text-white hover:bg-rose-500"
                          >
                            ✕ Deny
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* Live Transcripts */}
          <div className="mt-8 grid gap-4 border-t border-slate-800/80 pt-6 sm:grid-cols-2">
            {/* User Transcript Card */}
            <div className="rounded-2xl border border-slate-800 bg-slate-950/75 p-5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-[0.16em] text-slate-400">Your Speech</span>
                <span className="text-xs text-slate-500">Microphone</span>
              </div>
              <p className="mt-3 text-sm leading-relaxed text-slate-200">
                {userTranscript || <span className="italic text-slate-500">Say something to NOVA...</span>}
              </p>
            </div>

            {/* Agent Transcript Card */}
            <div className="rounded-2xl border border-cyan-500/20 bg-slate-950/85 p-5">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-[0.16em] text-cyan-300">
                  <span>{badgeStyle.icon}</span>
                  <span>{activeAgent.displayName}</span>
                </span>
                <span className="text-xs font-medium text-cyan-400/80">
                  {agentState === "thinking" ? "Thinking..." : agentState === "speaking" ? "Speaking" : "Response"}
                </span>
              </div>
              <p className="mt-3 text-sm leading-relaxed text-slate-100">
                {agentTranscript || lastAcknowledgement || (
                  <span className="italic text-slate-500">Waiting for response...</span>
                )}
              </p>
            </div>
          </div>

          {/* Quick Desktop Command Chips (Task 3) */}
          <div className="mt-6 flex flex-wrap items-center gap-2">
            <span className="mr-1 text-xs font-semibold uppercase tracking-wider text-slate-400">Quick:</span>
            {[
              { label: "Open Notepad", cmd: "open notepad" },
              { label: "Open VS Code", cmd: "open vs code" },
              { label: "Open YouTube", cmd: "open youtube" },
              { label: "Search Google", cmd: "search google for LiveKit agents" },
              { label: "Open Calculator", cmd: "open calculator" },
            ].map((chip) => (
              <button
                key={chip.cmd}
                type="button"
                onClick={() => void sendTypedText(chip.cmd)}
                disabled={status !== "connected" || isSendingTyped}
                className="inline-flex items-center gap-1.5 rounded-full border border-slate-700/80 bg-slate-900/75 px-3 py-1 text-xs font-medium text-slate-200 shadow-sm transition hover:border-cyan-400/60 hover:bg-cyan-500/15 hover:text-cyan-200 focus:outline-none focus:ring-2 focus:ring-cyan-400 focus:ring-offset-1 focus:ring-offset-[#02060c] disabled:cursor-not-allowed disabled:opacity-40"
                aria-label={`Execute: ${chip.label}`}
              >
                <span>⚡</span>
                <span>{chip.label}</span>
              </button>
            ))}
          </div>

          {/* Typed Input Box (Text Fallback & Accessibility) */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void sendTypedText(typedInput);
            }}
            className="mt-6 flex items-center gap-3 rounded-2xl border border-slate-700/80 bg-slate-950/90 p-2 shadow-sm focus-within:border-cyan-400/70 focus-within:ring-2 focus-within:ring-cyan-500/20"
          >
            <input
              type="text"
              value={typedInput}
              onChange={(e) => setTypedInput(e.target.value)}
              placeholder={
                status === "connected"
                  ? "Type your message or response (e.g. 'yes' / 'no')..."
                  : "Connect to NOVA voice workspace to send messages..."
              }
              disabled={status !== "connected" || isSendingTyped}
              className="flex-1 bg-transparent px-3 py-1.5 text-sm text-slate-100 placeholder-slate-500 focus:outline-none disabled:text-slate-600"
            />
            <button
              type="submit"
              disabled={status !== "connected" || !typedInput.trim() || isSendingTyped}
              className="inline-flex items-center gap-1.5 rounded-xl bg-cyan-500 px-4 py-2 text-xs font-semibold text-slate-950 shadow-sm transition hover:bg-cyan-400 disabled:cursor-not-allowed disabled:bg-slate-800 disabled:text-slate-500"
            >
              <span>Send</span>
              <span>↵</span>
            </button>
          </form>
          <div ref={audioContainerRef} className="sr-only" aria-live="polite" />
        </section>
      </div>
    </main>
  );
}

function ActivityIndicator({ active, label, stateText }: { active: boolean; label: string; stateText: string }) {
  return (
    <div
      className={`rounded-2xl border px-3 py-3 text-center transition ${
        active ? "border-cyan-400/50 bg-cyan-500/10" : "border-slate-800/90 bg-slate-900/60"
      }`}
    >
      <p className="truncate text-xs font-semibold uppercase tracking-[0.18em] text-slate-400">{label}</p>
      <p className={`mt-1 text-sm font-semibold ${active ? "text-cyan-300" : "text-slate-300"}`}>{stateText}</p>
    </div>
  );
}
