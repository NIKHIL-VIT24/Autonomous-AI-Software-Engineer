import Sidebar from "./Sidebar";
import Header from "./Header";

export default function MainLayout({ activeView, onSelectView, title, subtitle, children }) {
  return (
    <div className="app">
      <Sidebar activeView={activeView} onSelectView={onSelectView} />
      <main className="main">
        <Header title={title} subtitle={subtitle} />
        {children}
      </main>
    </div>
  );
}
