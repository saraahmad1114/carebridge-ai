import React, { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, Alert, Pressable, ScrollView, StyleSheet, Switch,
  Text, TextInput, View } from "react-native";
import { StatusBar } from "expo-status-bar";
import * as SecureStore from "expo-secure-store";
import * as DocumentPicker from "expo-document-picker";
import { api, API_BASE, setToken, DEMO_RESOURCES, Resource, Task, Appointment, Citation } from "./src/api";

const TABS = ["Home", "Assistant", "Resources", "Care", "Profile"] as const;
type Tab = (typeof TABS)[number];
type Msg = { role: string; text: string; citations?: Citation[]; proposed?: { title: string }[] };

export default function App() {
  const [tab, setTab] = useState<Tab>("Home");
  const [user, setUser] = useState<any>(null);
  const [demoMode, setDemoMode] = useState(false);
  const [largeText, setLargeText] = useState(false);
  const [email, setEmail] = useState("patient@carebridge.demo");
  const [password, setPassword] = useState("demo1234");
  const [name, setName] = useState("");
  const [onboarded, setOnboarded] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [dashboard, setDashboard] = useState<any>(null);
  const [messages, setMessages] = useState<Msg[]>([
    { role: "assistant", text: "Hi, I'm CareBridge. I help with healthcare navigation — appointments, referrals, resources, and follow-up tasks. I don't diagnose or prescribe. Try: “What is a referral?”" }]);
  const [input, setInput] = useState("");
  const [convId, setConvId] = useState<string | null>(null);
  const [history, setHistory] = useState<any[]>([]);
  const [query, setQuery] = useState("");
  const [resources, setResources] = useState<Resource[]>([]);
  const [selectedResource, setSelectedResource] = useState<Resource | null>(null);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [appointments, setAppointments] = useState<Appointment[]>([]);
  const [newTask, setNewTask] = useState("");
  const [prep, setPrep] = useState<any>(null);
  const [docStatus, setDocStatus] = useState("");
  const [docSummary, setDocSummary] = useState<any>(null);
  const [notifications, setNotifications] = useState<any[]>([]);
  const fs = largeText ? 20 : 16;

  const refresh = useCallback(async () => {
    if (demoMode) return;
    try {
      const [d, t, a, n, h] = await Promise.all([
        api<any>("/dashboard"), api<Task[]>("/tasks"), api<Appointment[]>("/appointments"),
        api<any[]>("/notifications"), api<any[]>("/chat/conversations")]);
      setDashboard(d); setTasks(t); setAppointments(a); setNotifications(n); setHistory(h);
    } catch (e: any) { setError(`Offline or backend asleep: ${e.message}. Demo mode is available from Profile.`); }
  }, [demoMode]);

  useEffect(() => { if (user && onboarded) refresh(); }, [user, onboarded, refresh]);
  useEffect(() => { loadResources(""); }, []);

  async function auth(mode: "login" | "register") {
    setLoading(true); setError("");
    try {
      const r = await api<any>(`/auth/${mode}`, { method: "POST",
        body: JSON.stringify(mode === "login" ? { email, password } : { email, password, name: name || "User" }) });
      setToken(r.token); setUser(r.user);
      try { await SecureStore.setItemAsync("carebridge_token", r.token); } catch {}
    } catch (e: any) {
      setError(`Could not reach backend (${e.message}). Free hosting may be asleep — wait ~60s and retry, or use demo mode.`);
    } finally { setLoading(false); }
  }

  function enterDemo() {
    setDemoMode(true); setOnboarded(true);
    setUser({ name: "Demo Patient (synthetic)", email: "patient@carebridge.demo", role: "patient",
              preferences: { large_text: largeText } });
    setTasks([{ id: "d1", title: "Bring insurance card and medication list", status: "open" },
              { id: "d2", title: "Call clinic to confirm appointment", status: "open" }]);
    setAppointments([{ id: "a1", title: "Primary care follow-up (synthetic)",
      scheduled_at: new Date(Date.now() + 3 * 864e5).toISOString(), provider: "Demo Clinic", status: "scheduled" }]);
    setResources(DEMO_RESOURCES);
  }

  async function sendChat() {
    const text = input.trim(); if (!text) return;
    setInput(""); setMessages(m => [...m, { role: "user", text }]); setLoading(true);
    try {
      if (demoMode) throw new Error("demo");
      const r = await api<any>("/chat/messages", { method: "POST",
        body: JSON.stringify({ message: text, conversation_id: convId }) });
      setConvId(r.conversation_id);
      setMessages(m => [...m, { role: "assistant", text: r.answer, citations: r.citations,
        proposed: r.proposed_tasks }]);
      refresh();
    } catch {
      setMessages(m => [...m, { role: "assistant",
        text: "Demo mode (backend unreachable/asleep): I can't answer from approved sources right now, so I won't guess. For emergencies call 911. Reconnect and ask again for a cited answer." }]);
    } finally { setLoading(false); }
  }

  async function confirmProposed(proposed: { title: string }[]) {
    if (demoMode) {
      setTasks(t => [...t, ...proposed.map((p, i) => ({ id: `d${Date.now()}${i}`, title: p.title, status: "open" }))]);
      return;
    }
    await api("/tasks/confirm", { method: "POST", body: JSON.stringify({ tasks: proposed }) });
    refresh(); Alert.alert("Saved", "Task saved after your confirmation.");
  }

  async function loadResources(q: string) {
    try {
      const r = await api<any>(`/resources/search?q=${encodeURIComponent(q)}`);
      setResources(r.results);
    } catch { setResources(DEMO_RESOURCES); }
  }

  async function addTask() {
    if (!newTask.trim()) return;
    if (demoMode) { setTasks(t => [...t, { id: `d${Date.now()}`, title: newTask, status: "open" }]); setNewTask(""); return; }
    await api("/tasks", { method: "POST", body: JSON.stringify({ title: newTask }) });
    setNewTask(""); refresh();
  }

  async function toggleTask(t: Task) {
    const status = t.status === "open" ? "completed" : "open";
    if (demoMode) { setTasks(ts => ts.map(x => x.id === t.id ? { ...x, status } : x)); return; }
    await api(`/tasks/${t.id}`, { method: "PATCH", body: JSON.stringify({ status }) }); refresh();
  }

  function deleteTask(t: Task) {
    Alert.alert("Delete task?", t.title, [
      { text: "Cancel", style: "cancel" },
      { text: "Delete", style: "destructive", onPress: async () => {
        if (demoMode) { setTasks(ts => ts.filter(x => x.id !== t.id)); return; }
        await api(`/tasks/${t.id}?confirm=true`, { method: "DELETE" }); refresh();
      }}]);
  }

  async function loadPrep(a: Appointment) {
    if (demoMode) {
      setPrep({ suggested_questions: ["What should I know about my follow-up?", "When will results arrive?",
        "Who do I call with questions?"], checklist: ["Photo ID", "Insurance card", "Medication list"] });
      return;
    }
    setPrep(await api(`/appointments/${a.id}/prep`, { method: "POST" }));
  }

  async function pickDocument() {
    const picked = await DocumentPicker.getDocumentAsync({ type: ["application/pdf", "text/plain"] });
    if (picked.canceled || !picked.assets?.length) return;
    const asset = picked.assets[0];
    setDocStatus(`Uploading ${asset.name}…`); setDocSummary(null);
    if (demoMode) { setDocStatus("Demo mode: upload disabled while backend is unreachable."); return; }
    try {
      const form = new FormData();
      form.append("file", { uri: asset.uri, name: asset.name, type: asset.mimeType ?? "application/pdf" } as any);
      const token = await SecureStore.getItemAsync("carebridge_token").catch(() => null);
      const res = await fetch(`${API_BASE}/documents/upload`, { method: "POST", body: form,
        headers: token ? { Authorization: `Bearer ${token}` } : {} });
      if (!res.ok) throw new Error(await res.text());
      const doc = await res.json();
      setDocStatus(`Status: ${doc.status} · ${doc.page_count} page(s)` +
        (doc.injection_flagged ? " · instruction-like text in document was neutralized" : ""));
      if (doc.status === "completed")
        setDocSummary(await api(`/documents/${doc.id}/summarize`, { method: "POST" }));
      refresh();
    } catch (e: any) { setDocStatus(`Upload failed: ${e.message}`); }
  }

  const T = ({ children, style }: any) =>
    <Text style={[{ fontSize: fs, color: "#14213d" }, style]}>{children}</Text>;
  const Card = ({ children }: any) => <View style={s.card}>{children}</View>;
  const Btn = ({ label, onPress }: any) => (
    <Pressable accessibilityRole="button" style={s.btn} onPress={onPress}>
      <Text style={{ color: "#fff", fontSize: fs, fontWeight: "600" }}>{label}</Text></Pressable>);

  if (!user) return (
    <ScrollView contentContainerStyle={s.container}>
      <StatusBar style="dark" />
      <Text style={s.h1}>CareBridge AI</Text>
      <T>Understand care instructions, prepare for appointments, find community resources, and organize follow-up tasks.</T>
      <Card><T style={s.bold}>Prototype — synthetic data only. Not HIPAA compliant. Does not diagnose, prescribe, or replace your care team. Emergencies: call 911.</T></Card>
      {!!error && <Card><T>{error}</T></Card>}
      <TextInput accessibilityLabel="Name (for register)" style={[s.input, { fontSize: fs }]} placeholder="Name (register only)" value={name} onChangeText={setName} />
      <TextInput accessibilityLabel="Email" style={[s.input, { fontSize: fs }]} placeholder="Email" autoCapitalize="none" value={email} onChangeText={setEmail} />
      <TextInput accessibilityLabel="Password" style={[s.input, { fontSize: fs }]} placeholder="Password" secureTextEntry value={password} onChangeText={setPassword} />
      {loading ? <ActivityIndicator /> : <>
        <Btn label="Log in" onPress={() => auth("login")} />
        <Btn label="Register" onPress={() => auth("register")} />
        <Btn label="Use demo mode (synthetic, offline)" onPress={enterDemo} />
      </>}
      <T>Demo account: patient@carebridge.demo / demo1234</T>
    </ScrollView>);

  if (!onboarded) return (
    <ScrollView contentContainerStyle={s.container}>
      <Text style={s.h1}>Welcome, {user.name}</Text>
      <Card><T>1. Ask navigation questions — answers cite approved sources, or say when evidence is missing.</T></Card>
      <Card><T>2. Upload discharge or visit documents for a plain-language summary. Proposed tasks save only after you confirm.</T></Card>
      <Card><T>3. Track appointments, prep questions, resources, and follow-up tasks in one place.</T></Card>
      <Card><T style={s.bold}>Never enter real medical records in this prototype. Synthetic data only.</T></Card>
      <Btn label="Get started" onPress={() => setOnboarded(true)} />
    </ScrollView>);

  return (
    <View style={{ flex: 1, backgroundColor: "#f6f8fb" }}>
      <StatusBar style="dark" />
      <ScrollView contentContainerStyle={s.container}>
        <Text style={s.h1}>{tab}</Text>
        {demoMode && <Card><T style={s.bold}>DEMO MODE — backend unreachable/asleep. Synthetic data only.</T></Card>}
        {!!error && <Card><T>{error}</T></Card>}
        {loading && <ActivityIndicator />}

        {tab === "Home" && <>
          <Card><T style={s.bold}>Hello, {user.name}</T>
            <T>{notifications.filter(n => !n.read_at).length} unread notification(s)</T></Card>
          <Text style={s.h2}>Upcoming appointments</Text>
          {appointments.length === 0 ? <T>No appointments yet. Add one in Care.</T> :
            appointments.map(a => <Card key={a.id}><T style={s.bold}>{a.title}</T>
              <T>{new Date(a.scheduled_at).toLocaleString()} · {a.provider ?? ""}</T></Card>)}
          <Text style={s.h2}>Open tasks</Text>
          {tasks.filter(t => t.status === "open").length === 0 ? <T>All caught up.</T> :
            tasks.filter(t => t.status === "open").map(t => <Card key={t.id}><T>{t.title}</T></Card>)}
          <Btn label="Ask the assistant" onPress={() => setTab("Assistant")} />
          <Btn label="Find resources" onPress={() => setTab("Resources")} />
          <Text style={s.h2}>Notifications</Text>
          {notifications.length === 0 ? <T>No notifications.</T> :
            notifications.slice(0, 5).map(n => <Card key={n.id}><T>{n.message}</T></Card>)}
        </>}

        {tab === "Assistant" && <>
          {messages.map((m, i) => <Card key={i}>
            <T style={s.bold}>{m.role === "user" ? "You" : "CareBridge"}</T><T>{m.text}</T>
            {!!m.citations?.length && <T>Sources: {m.citations.map(c => `${c.title} (${c.source}${c.verified_at ? `, verified ${c.verified_at}` : ""})`).join("; ")}</T>}
            {!!m.proposed?.length && <>
              <T style={s.bold}>Proposed task (not saved yet): {m.proposed[0].title}</T>
              <Btn label="Confirm — save task" onPress={() => confirmProposed(m.proposed!)} />
            </>}
          </Card>)}
          <TextInput accessibilityLabel="Message" style={[s.input, { fontSize: fs }]}
            placeholder="Ask about referrals, discharge, resources…" value={input} onChangeText={setInput} />
          <Btn label="Send" onPress={sendChat} />
          <Text style={s.h2}>Conversation history</Text>
          {history.length === 0 ? <T>No past conversations.</T> :
            history.map(h => <Card key={h.id}><T>{h.title}</T></Card>)}
          <Text style={s.h2}>Document understanding</Text>
          <Btn label="Upload PDF / text document" onPress={pickDocument} />
          {!!docStatus && <Card><T>{docStatus}</T></Card>}
          {docSummary && <Card>
            <T style={s.bold}>Summary (compare with original)</T>
            {docSummary.summary.map((x: any, i: number) => <T key={i}>• {x.text} (p.{x.page})</T>)}
            {!!docSummary.proposed_tasks?.length && <>
              <T style={s.bold}>Proposed follow-ups — not saved until you confirm:</T>
              {docSummary.proposed_tasks.map((t: any, i: number) => <T key={i}>• {t.title} (p.{t.source_page})</T>)}
              <Btn label="Confirm all proposed tasks" onPress={() => confirmProposed(docSummary.proposed_tasks)} />
            </>}
            <T>{docSummary.note}</T>
          </Card>}
        </>}

        {tab === "Resources" && <>
          <TextInput accessibilityLabel="Search resources" style={[s.input, { fontSize: fs }]}
            placeholder="Search food, transport, clinic…" value={query} onChangeText={setQuery} />
          <Btn label="Search" onPress={() => loadResources(query)} />
          {resources.length === 0 ? <T>No resources matched. Try “food” or “clinic”.</T> :
            resources.map(r => <Pressable key={r.id} onPress={() => setSelectedResource(r)}>
              <Card><T style={s.bold}>{r.name}</T><T>{r.category} · {r.location}</T>
                <T>Source: {r.source} · verified {r.verified_at}{r.needs_confirmation ? " · NEEDS CONFIRMATION" : ""}</T></Card>
            </Pressable>)}
          {selectedResource && <Card>
            <T style={s.bold}>{selectedResource.name}</T>
            <T>Eligibility: {selectedResource.eligibility}</T>
            <T>Phone: {selectedResource.phone ?? "—"}</T>
            <T>Provenance: {selectedResource.source}, last verified {selectedResource.verified_at}.
              {selectedResource.needs_confirmation ? " Call to confirm before going." : ""}</T>
          </Card>}
        </>}

        {tab === "Care" && <>
          <Text style={s.h2}>Appointments</Text>
          {appointments.length === 0 ? <T>No appointments yet.</T> : appointments.map(a =>
            <Card key={a.id}><T style={s.bold}>{a.title}</T>
              <T>{new Date(a.scheduled_at).toLocaleString()} · {a.location ?? ""}</T>
              <Btn label="Prepare: questions + checklist" onPress={() => loadPrep(a)} /></Card>)}
          {prep && <Card><T style={s.bold}>Suggested questions</T>
            {prep.suggested_questions.map((q: string, i: number) => <T key={i}>• {q}</T>)}
            <T style={s.bold}>Checklist</T>
            {prep.checklist.map((q: string, i: number) => <T key={i}>☐ {q}</T>)}</Card>}
          <Text style={s.h2}>Care tasks</Text>
          <TextInput accessibilityLabel="New task" style={[s.input, { fontSize: fs }]}
            placeholder="New follow-up task…" value={newTask} onChangeText={setNewTask} />
          <Btn label="Add task" onPress={addTask} />
          {tasks.length === 0 ? <T>No tasks yet.</T> : tasks.map(t =>
            <Card key={t.id}><T>{t.status === "completed" ? "✓ " : ""}{t.title}</T>
              <Btn label={t.status === "open" ? "Mark complete" : "Reopen"} onPress={() => toggleTask(t)} />
              <Btn label="Delete (asks to confirm)" onPress={() => deleteTask(t)} /></Card>)}
        </>}

        {tab === "Profile" && <>
          <Card><T style={s.bold}>{user.name}</T><T>{user.email} · {user.role}</T></Card>
          <Card><T>Large text</T>
            <Switch accessibilityLabel="Large text" value={largeText} onValueChange={setLargeText} /></Card>
          <Card><T style={s.bold}>Privacy</T>
            <T>Prototype with synthetic data only. Not HIPAA compliant. Do not enter real medical records.
               Backend store is in-memory and resets on restart. AI keys stay server-side; the app holds none.</T></Card>
          <Card><T style={s.bold}>Safety</T>
            <T>CareBridge does not diagnose, prescribe, or change medication. Emergencies: call 911.
               US crisis line: call/text 988.</T></Card>
          {demoMode
            ? <Btn label="Exit demo mode" onPress={() => { setDemoMode(false); setUser(null); }} />
            : <Btn label="Log out" onPress={async () => {
                setToken(null); setUser(null); setOnboarded(false);
                try { await SecureStore.deleteItemAsync("carebridge_token"); } catch {} }} />}
        </>}
      </ScrollView>
      <View style={s.tabbar}>
        {TABS.map(t => <Pressable key={t} accessibilityRole="tab" style={s.tabBtn} onPress={() => setTab(t)}>
          <Text style={{ fontSize: 14, fontWeight: tab === t ? "800" : "400",
            color: tab === t ? "#0b5cad" : "#445" }}>{t}</Text></Pressable>)}
      </View>
    </View>);
}

const s = StyleSheet.create({
  container: { padding: 20, paddingTop: 56, gap: 12, backgroundColor: "#f6f8fb" },
  h1: { fontSize: 30, fontWeight: "800", color: "#0b3d66" },
  h2: { fontSize: 20, fontWeight: "700", color: "#0b3d66", marginTop: 8 },
  bold: { fontWeight: "700" },
  card: { backgroundColor: "#fff", borderRadius: 14, padding: 14, gap: 6,
    borderWidth: 1, borderColor: "#d7e3f0" },
  input: { backgroundColor: "#fff", borderRadius: 12, padding: 14, minHeight: 52,
    borderWidth: 1, borderColor: "#b9cadd" },
  btn: { backgroundColor: "#0b5cad", borderRadius: 12, padding: 14, minHeight: 52,
    alignItems: "center", justifyContent: "center" },
  tabbar: { flexDirection: "row", borderTopWidth: 1, borderTopColor: "#d7e3f0",
    backgroundColor: "#fff", paddingBottom: 18, paddingTop: 10 },
  tabBtn: { flex: 1, alignItems: "center", minHeight: 44, justifyContent: "center" },
});
