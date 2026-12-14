import React from 'react';

const About = () => (
  <div className="min-h-screen flex flex-col items-center justify-center px-6 py-12 bg-gradient-to-br from-purple-50 to-white">
    <div className="max-w-2xl w-full bg-white rounded-3xl shadow-2xl p-10">
      <h1 className="text-3xl font-bold mb-4 text-purple-700">About Us</h1>
      <p className="text-lg text-gray-700 mb-6">
        GradePredictor is dedicated to helping educators and students achieve their best outcomes. Our platform uses data-driven insights to forecast grades, highlight risks, and recommend targeted interventions. We believe in empowering teachers and learners with actionable information for success.
      </p>
      <p className="text-md text-gray-500">
        Founded in 2025, our mission is to make education more transparent, supportive, and effective for everyone.
      </p>
    </div>
  </div>
);

export default About;
