import { Link, NavLink, Route, Routes } from 'react-router-dom';
import { ChatPage } from './pages/Chat';
import { AgentsPage } from './pages/Agents';

function Dashboard() {
  return (
    <section data-testid="dashboard-page" className="page">
      <h1 data-testid="command-center-heading">Command Center</h1>
      <p>Choose a workspace: start a chat or manage your agents.</p>
      <nav>
        <Link to="/chat" data-testid="nav-chat">
          Chat
        </Link>
        <Link to="/agents" data-testid="nav-agents">
          Agents
        </Link>
      </nav>
    </section>
  );
}

export function App() {
  return (
    <div data-testid="app-shell" className="app-shell">
      <nav className="app-nav">
        <NavLink to="/" data-testid="nav-dashboard">
          Dashboard
        </NavLink>
        <NavLink to="/chat" data-testid="nav-chat-nav">
          Chat
        </NavLink>
        <NavLink to="/agents" data-testid="nav-agents-nav">
          Agents
        </NavLink>
      </nav>
      <main>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route
            path="/chat"
            element={<ChatPage conversationId="default" />}
          />
          <Route path="/agents" element={<AgentsPage />} />
          <Route path="*" element={<Dashboard />} />
        </Routes>
      </main>
    </div>
  );
}

export default App;
