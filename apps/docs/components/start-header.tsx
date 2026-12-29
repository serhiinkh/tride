/** Photo with the title of the docs, only on the start page. */
export function StartHeader({ title }: { title: string }) {
  return (
    <header
      title="Photo by @hanness on Unsplash"
      className="relative flex aspect-[16/9] flex-col justify-end overflow-hidden rounded-xl sm:aspect-[5/2]"
    >
      {/* https://unsplash.com/photos/grayscale-photograph-of-forest-and-mountain-RcZw8HE5ihU */}
      <img
        src={`${process.env.NEXT_PUBLIC_DOCS_BASE_PATH}/header.webp`}
        alt="Rocky mountain above a dark forest."
        className="absolute inset-0 size-full object-cover object-[50%_45%]"
      />
      <h1 className="relative p-5 text-2xl font-semibold tracking-tight text-white sm:px-8 sm:py-7 sm:text-4xl">
        {title}
      </h1>
    </header>
  );
}
