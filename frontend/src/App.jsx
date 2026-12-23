import ApplicationFlow from './components/ApplicationFlow';

export default function App() {
  return (
    <div className="min-h-screen bg-brand-beige py-8 px-4">
      <div className="mx-auto max-w-2xl">
        <header className="mb-8">
          <div className="flex items-center gap-3 mb-4">
            <div className="h-8 w-8 rounded bg-brand-teal flex items-center justify-center text-white font-bold text-sm">
              VR
            </div>
            <span className="font-bold tracking-widest text-brand-deep">
              VR CONCEPT
            </span>
          </div>
          <h1 className="text-2xl font-bold text-brand-graphite">
            Передача авторских материалов
          </h1>
          <p className="text-sm text-brand-gray mt-1">
            Оформление сопроводительных документов
          </p>
        </header>

        <div className="rounded-xl bg-brand-white p-6 shadow-sm border border-brand-gray/10">
          <ApplicationFlow />
        </div>
      </div>
    </div>
  );
}
